import discord
import aiohttp
from discord.ext import commands
from discord import app_commands
import asyncio
import re
import random
import tempfile
import zipfile
from urllib.parse import unquote, urlsplit

from bot.core.settings import get_settings, upsert_settings
from bot.utils.permissions import has_admin_rights
from bot.utils.logger import get_logger
from .download import read_embed_media
from .forwarder import (
    forward_image, forward_video, forward_youtube, forward_twitch_clip,
    check_already_posted, YOUTUBE_PATTERN, TWITCH_CLIP_PATTERN,
    IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
)

logger = get_logger("media")

INSTANCE_DELAY = random.uniform(0.2, 1.5)


def _zip_media_files(files: list[tuple[str, bytes]]) -> tempfile.SpooledTemporaryFile:
    buffer = tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
    with zipfile.ZipFile(
        buffer, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=1,
    ) as archive:
        for filename, content in files:
            archive.writestr(filename, content)
    buffer.seek(0)
    return buffer


class SetupMediaView(discord.ui.View):
    def __init__(self, guild_id: int, current_config: dict | None = None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.image_channel_id: str | None = None
        cfg = current_config or {}
        self.feature_images  = bool(cfg.get("forward_images",  True))
        self.feature_videos  = bool(cfg.get("forward_videos",  True))
        self.feature_youtube = bool(cfg.get("forward_youtube", True))
        self.feature_twitch  = bool(cfg.get("forward_twitch",  True))
        if cfg.get("image_channel_id"):
            self.image_channel_id = str(cfg["image_channel_id"])
        channel_select = discord.ui.ChannelSelect(
            placeholder="📺 Ziel-Kanal für weitergeleitete Medien",
            min_values=1, max_values=1,
            channel_types=[discord.ChannelType.text],
        )
        channel_select.callback = self.channel_callback
        self.add_item(channel_select)
        self._rebuild_buttons()

    def _rebuild_buttons(self):
        for item in [i for i in self.children if isinstance(i, discord.ui.Button)]:
            self.remove_item(item)

        def make_toggle(label, emoji, feature, state):
            btn = discord.ui.Button(
                label=f"{label}: {'AN ✅' if state else 'AUS ❌'}",
                emoji=emoji,
                style=discord.ButtonStyle.success if state else discord.ButtonStyle.secondary,
            )
            async def callback(interaction: discord.Interaction, f=feature):
                setattr(self, f, not getattr(self, f))
                self._rebuild_buttons()
                await interaction.response.edit_message(embed=self._build_embed(), view=self)
            btn.callback = callback
            return btn

        self.add_item(make_toggle("Bilder",  "📷", "feature_images",  self.feature_images))
        self.add_item(make_toggle("Videos",  "🎥", "feature_videos",  self.feature_videos))
        self.add_item(make_toggle("YouTube", "▶️", "feature_youtube", self.feature_youtube))
        self.add_item(make_toggle("Twitch",  "💜", "feature_twitch",  self.feature_twitch))

        save_btn = discord.ui.Button(
            label="💾 Speichern",
            style=discord.ButtonStyle.success,
            disabled=self.image_channel_id is None
        )
        save_btn.callback = self.save_callback
        self.add_item(save_btn)

    def _build_embed(self) -> discord.Embed:
        embed = discord.Embed(
            title="⚙️ Media-Weiterleitung Setup",
            description="Wähle den Ziel-Kanal und aktiviere/deaktiviere die Features.",
            color=discord.Color.blurple()
        )
        embed.add_field(name="📺 Ziel-Kanal", value=f"<#{self.image_channel_id}>" if self.image_channel_id else "*Nicht ausgewählt*", inline=False)
        embed.add_field(name="🔧 Features", value=(
            f"📷 Bilder: {'✅ AN' if self.feature_images else '❌ AUS'}\n"
            f"🎥 Videos: {'✅ AN' if self.feature_videos else '❌ AUS'}\n"
            f"▶️ YouTube: {'✅ AN' if self.feature_youtube else '❌ AUS'}\n"
            f"💜 Twitch: {'✅ AN' if self.feature_twitch else '❌ AUS'}"
        ), inline=False)
        return embed

    async def channel_callback(self, interaction: discord.Interaction):
        self.image_channel_id = interaction.data['values'][0]
        self._rebuild_buttons()
        await interaction.response.edit_message(embed=self._build_embed(), view=self)

    async def save_callback(self, interaction: discord.Interaction):
        try:
            await upsert_settings(str(self.guild_id), {
                "image_channel_id": self.image_channel_id,
                "forward_images":   self.feature_images,
                "forward_videos":   self.feature_videos,
                "forward_youtube":  self.feature_youtube,
                "forward_twitch":   self.feature_twitch,
            })
            embed = self._build_embed()
            embed.color = discord.Color.green()
            embed.title = "✅ Media-Setup gespeichert!"
            for item in self.children:
                item.disabled = True
            await interaction.response.edit_message(embed=embed, view=self)
        except Exception as e:
            if interaction.response.is_done():
                await interaction.followup.send(f"❌ Fehler: {e}", ephemeral=True)
            else:
                await interaction.response.send_message(f"❌ Fehler: {e}", ephemeral=True)


class MediaCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    media = app_commands.Group(
        name="media",
        description="Medien Weiterleitungssystem"
    )
    @media.command(name="setup_media", description="Konfiguriere die Medien-Weiterleitung")
    async def setup_media(self, interaction: discord.Interaction):
        if not has_admin_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        current_config = await get_settings(str(interaction.guild_id))
        view = SetupMediaView(interaction.guild_id, current_config)
        await interaction.response.send_message(embed=view._build_embed(), view=view, ephemeral=True)

    @media.command(name="bearbeiten", description="Bearbeite die Medien-Weiterleitung")
    async def media_bearbeiten(self, interaction: discord.Interaction):
        await self.setup_media.callback(self, interaction)

    @media.command(name="exportieren", description="Lade alle Medien aus dem Medienkanal als ZIP herunter")
    async def media_exportieren(self, interaction: discord.Interaction):
        if not interaction.guild_id:
            await interaction.response.send_message(
                "❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True
            )
            return
        if not has_admin_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        config = await get_settings(str(interaction.guild_id))
        channel_id = (config or {}).get("image_channel_id")
        if not channel_id:
            await interaction.response.send_message(
                "❌ Es ist noch kein Medienkanal eingerichtet.", ephemeral=True
            )
            return

        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                channel = None
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message(
                "❌ Der konfigurierte Medienkanal ist nicht erreichbar.", ephemeral=True
            )
            return

        # Keep source messages intact; export replies are visible only to the requester.
        await interaction.response.defer(ephemeral=True, thinking=True)
        # Discord limits uploads according to the guild's current upload limit.
        upload_limit = channel.guild.filesize_limit
        reserve = min(512 * 1024, max(32 * 1024, upload_limit // 100))
        target_chunk_size = max(1, upload_limit - reserve)
        current_files: list[tuple[str, bytes]] = []
        current_raw_size = 0
        found_count = 0
        sent_count = 0
        skipped_count = 0
        chunk_count = 0
        used_names: set[str] = set()
        downloaded_urls: set[str] = set()
        source_cache: dict = {}

        async def send_zip_group(files: list[tuple[str, bytes]]) -> None:
            nonlocal chunk_count, skipped_count, sent_count
            if not files:
                return
            archive_buffer = _zip_media_files(files)
            size = archive_buffer.seek(0, 2)
            archive_buffer.seek(0)
            if size > upload_limit:
                archive_buffer.close()
                if len(files) == 1:
                    skipped_count += 1
                    return
                midpoint = len(files) // 2
                await send_zip_group(files[:midpoint])
                await send_zip_group(files[midpoint:])
                return

            chunk_count += 1
            sent_count += len(files)
            try:
                await interaction.followup.send(
                    content=f"📦 Medienexport: ZIP-Teil {chunk_count}",
                    file=discord.File(archive_buffer, filename=f"medien_export_{chunk_count:02d}.zip"),
                    ephemeral=True,
                )
            finally:
                archive_buffer.close()

        async def flush_current_chunk() -> None:
            nonlocal current_files, current_raw_size
            await send_zip_group(current_files)
            current_files = []
            current_raw_size = 0

        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=60)
            ) as session:
                async for message in channel.history(limit=None, oldest_first=True):
                    for attachment in message.attachments:
                        base_name = attachment.filename.replace("\\", "/").rsplit("/", 1)[-1] or "medium"
                        archive_name = base_name
                        if archive_name in used_names:
                            archive_name = f"{message.id}_{attachment.id}_{base_name}"
                        used_names.add(archive_name)
                        try:
                            content = await attachment.read()
                        except discord.HTTPException as error:
                            skipped_count += 1
                            logger.warning(
                                "[media_exportieren] Anhang %s nicht abrufbar (HTTP %s)",
                                attachment.id, error.status,
                            )
                            continue
                        if current_files and current_raw_size + len(content) > target_chunk_size:
                            await flush_current_chunk()
                        if len(content) > target_chunk_size:
                            await send_zip_group([(archive_name, content)])
                        else:
                            current_files.append((archive_name, content))
                            current_raw_size += len(content)
                            if current_raw_size >= target_chunk_size:
                                await flush_current_chunk()
                        found_count += 1

                    # Forwarded images and video links are embeds, so they do
                    # not appear in message.attachments.
                    embed_urls: list[str] = []
                    for embed in message.embeds:
                        if embed.image and embed.image.url:
                            embed_urls.append(embed.image.url)
                        if embed.thumbnail and embed.thumbnail.url:
                            embed_urls.append(embed.thumbnail.url)
                        for field in embed.fields:
                            if field.name == "🎬 Video":
                                match = re.search(r"\((https?://[^)]+)\)", field.value)
                                if match:
                                    embed_urls.append(match.group(1))

                    for url in embed_urls:
                        if url in downloaded_urls:
                            continue
                        downloaded_urls.add(url)
                        try:
                            content = await read_embed_media(
                                session, self.bot, message, url, source_cache,
                            )
                            url_name = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
                            base_name = url_name or f"embed_{message.id}_{found_count + 1}.bin"
                            base_name = base_name.replace("\\", "_").replace("/", "_")
                            archive_name = base_name
                            if archive_name in used_names:
                                stem, dot, suffix = base_name.rpartition(".")
                                prefix = f"{message.id}_{found_count + 1}_"
                                archive_name = f"{prefix}{stem}.{suffix}" if dot else f"{prefix}{base_name}"
                            used_names.add(archive_name)
                            if current_files and current_raw_size + len(content) > target_chunk_size:
                                await flush_current_chunk()
                            if len(content) > target_chunk_size:
                                await send_zip_group([(archive_name, content)])
                            else:
                                current_files.append((archive_name, content))
                                current_raw_size += len(content)
                                if current_raw_size >= target_chunk_size:
                                    await flush_current_chunk()
                            found_count += 1
                        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                            skipped_count += 1
                            logger.warning(
                                "[media_exportieren] Medium in Nachricht %s nicht abrufbar (%s, HTTP %s)",
                                message.id, type(e).__name__, getattr(e, "status", "unbekannt"),
                            )

            await flush_current_chunk()
            if not found_count:
                await interaction.followup.send(
                    f"⚠️ {skipped_count} Medien gefunden, aber keine Datei konnte geladen werden. "
                    "Die Links sind möglicherweise nicht mehr gültig oder die Originalnachrichten nicht erreichbar."
                    if skipped_count else
                    "ℹ️ Im Medienkanal wurden keine herunterladbaren Medien gefunden.",
                    ephemeral=True,
                )
                return

            if not sent_count:
                await interaction.followup.send(
                    "❌ Keine der gefundenen Dateien passt in das Upload-Limit dieses Servers.",
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                f"✅ {sent_count} Datei(en) in {chunk_count} ZIP-Teil(en) aus {channel.mention} exportiert."
                + (f" {skipped_count} Datei(en) waren zu groß." if skipped_count else ""),
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send(
                "❌ Der Bot darf den Medienkanal nicht lesen oder den Export nicht senden.",
                ephemeral=True,
            )
        except discord.HTTPException as e:
            logger.error(f"[media_exportieren] Discord-Fehler: {e}")
            await interaction.followup.send(
                "❌ Beim Laden oder Senden der Medien ist ein Discord-Fehler aufgetreten.",
                ephemeral=True,
            )
        except Exception as e:
            logger.error(f"[media_exportieren] Fehler: {e}")
            await interaction.followup.send(
                "❌ Der Medienexport ist fehlgeschlagen.",
                ephemeral=True,
            )

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot:
            return
        if not message.guild:
            return

        image_attachments, video_attachments = [], []
        for a in message.attachments:
            fn = a.filename.lower()
            is_image = (a.content_type and a.content_type.startswith("image/")) or any(fn.endswith(e) for e in IMAGE_EXTENSIONS)
            is_video = (a.content_type and a.content_type.startswith("video/")) or any(fn.endswith(e) for e in VIDEO_EXTENSIONS)
            if is_image:   image_attachments.append(a)
            elif is_video: video_attachments.append(a)

        youtube_urls = YOUTUBE_PATTERN.findall(message.content) if message.content else []
        twitch_urls  = TWITCH_CLIP_PATTERN.findall(message.content) if message.content else []

        if not (image_attachments or video_attachments or youtube_urls or twitch_urls):
            return

        try:
            config = await get_settings(str(message.guild.id))
            if not config or not config.get("image_channel_id"):
                return
            image_channel = self.bot.get_channel(int(config["image_channel_id"]))
            if not image_channel or message.channel.id == image_channel.id:
                return

            fw_images  = config.get("forward_images",  True)
            fw_videos  = config.get("forward_videos",  True)
            fw_youtube = config.get("forward_youtube", True)
            fw_twitch  = config.get("forward_twitch",  True)

            active = (
                (fw_images  and image_attachments) or
                (fw_videos  and video_attachments) or
                (fw_youtube and youtube_urls)       or
                (fw_twitch  and twitch_urls)
            )
            if not active:
                return

            await asyncio.sleep(INSTANCE_DELAY)
            if await check_already_posted(self.bot, image_channel, message.id):
                return

            if fw_images:
                for a in image_attachments:
                    await forward_image(image_channel, a, message)
            if fw_videos:
                for a in video_attachments:
                    await forward_video(image_channel, a, message)
            if fw_youtube:
                for url in youtube_urls:
                    await forward_youtube(image_channel, url, message)
            if fw_twitch:
                for url in twitch_urls:
                    await forward_twitch_clip(image_channel, url, message)
        except Exception as e:
            logger.error(f"[on_message] Fehler: {e}")


async def setup(bot: commands.Bot):
    await bot.add_cog(MediaCog(bot))
