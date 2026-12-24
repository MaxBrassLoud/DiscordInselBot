from __future__ import annotations

import asyncio
import re
import time

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.supabase_client import get_service_supabase
from bot.features.cc_setup_link import send_setup_link
from bot.utils.permissions import has_command_rights
from bot.utils.logger import get_logger

logger = get_logger("cc_announcements")


def _read_config(server_id: str) -> dict | None:
    result = (get_service_supabase().table("cc_announcement_config").select("*")
              .eq("server_id", server_id).limit(1).execute())
    return result.data[0] if result.data else None


def _save_config(data: dict) -> None:
    get_service_supabase().table("cc_announcement_config").upsert(data, on_conflict="server_id").execute()


def _claim(server_id: str, message_id: str) -> bool:
    try:
        get_service_supabase().table("cc_announcement_processed_messages").insert({
            "server_id": server_id, "message_id": message_id,
        }).execute()
        return True
    except Exception:
        return False


def _release(server_id: str, message_id: str) -> None:
    get_service_supabase().table("cc_announcement_processed_messages").delete() \
        .eq("server_id", server_id).eq("message_id", message_id).execute()


def _keywords(raw: str) -> list[str]:
    return [word.strip().casefold() for word in str(raw or "").splitlines() if word.strip()]


def _matches_channel(config: dict, kind: str, source_channel_id: str, destination_channel_id: str) -> bool:
    source = str(config.get(f"{kind}_source_channel_id") or "")
    destination = str(config.get(f"{kind}_target_channel_id") or "")
    if source:
        return source == source_channel_id and (not destination or destination == destination_channel_id)
    return bool(destination and destination == destination_channel_id)


def _searchable_text(message: discord.Message) -> str:
    parts = [message.content or ""]
    for embed in message.embeds:
        parts.extend((embed.title or "", embed.description or ""))
        parts.extend(f"{field.name} {field.value}" for field in embed.fields)
    return " ".join(parts).casefold()


class CCAnnouncementCog(commands.Cog):
    cc_ankuendigungen = app_commands.Group(
        name="cc_ankuendigungen", description="Weitergeleitete CC-Server-Nachrichten",
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._cache: dict[str, tuple[float, dict | None]] = {}

    @cc_ankuendigungen.command(name="setup", description="Richte Rollen-Pings für CC-Ankündigungen ein")
    @app_commands.describe(
        quellserver_ids="IDs der ursprünglichen CC-Server, mit Komma getrennt",
        updates_zielkanal="Kanal, in dem Discord Server Updates weiterleitet",
        survival_zielkanal="Kanal, in dem Discord Survival Server Events weiterleitet",
        updates_quellkanal_id="Optionale ID des ursprünglichen Server-Updates-Kanals",
        survival_quellkanal_id="Optionale ID des ursprünglichen Survival-Event-Kanals",
        events_rolle="Rolle für Events auf eigener Welt",
        survival_rolle="Rolle für Survival Server",
        event_suchwoerter="Suchbegriffe für eigene Welten, durch Komma getrennt",
        survival_suchwoerter="Suchbegriffe für Survival-Updates, durch Komma getrennt",
        aktiv="Rollen-Pings aktivieren oder deaktivieren",
    )
    async def announcement_setup(
        self,
        interaction: discord.Interaction,
        quellserver_ids: str | None = None,
        updates_zielkanal: discord.TextChannel | None = None,
        survival_zielkanal: discord.TextChannel | None = None,
        updates_quellkanal_id: str | None = None,
        survival_quellkanal_id: str | None = None,
        events_rolle: discord.Role | None = None,
        survival_rolle: discord.Role | None = None,
        event_suchwoerter: str | None = None,
        survival_suchwoerter: str | None = None,
        aktiv: bool | None = None,
    ) -> None:
        if not interaction.guild_id:
            await interaction.response.send_message("❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        values = (
            quellserver_ids, updates_zielkanal, survival_zielkanal,
            updates_quellkanal_id, survival_quellkanal_id, events_rolle,
            survival_rolle, event_suchwoerter, survival_suchwoerter, aktiv,
        )
        if all(value is None for value in values):
            await send_setup_link(interaction, path="cc-announcements", title="CC-Ankündigungen")
            return

        server_id = str(interaction.guild_id)
        try:
            current = await asyncio.to_thread(_read_config, server_id) or {}
        except Exception as exc:
            logger.error("CC-Setup konnte Konfiguration nicht laden: %s", exc)
            await interaction.response.send_message("❌ Konfiguration nicht verfügbar.", ephemeral=True)
            return
        data = {
            "server_id": server_id,
            "enabled": bool(current.get("enabled")),
            "allowed_source_guild_ids": str(current.get("allowed_source_guild_ids") or ""),
            "updates_source_channel_id": current.get("updates_source_channel_id"),
            "updates_target_channel_id": current.get("updates_target_channel_id"),
            "survival_events_source_channel_id": current.get("survival_events_source_channel_id"),
            "survival_events_target_channel_id": current.get("survival_events_target_channel_id"),
            "cc_events_role_id": current.get("cc_events_role_id"),
            "survival_role_id": current.get("survival_role_id"),
            "world_event_keywords": str(current.get("world_event_keywords") or ""),
            "survival_update_keywords": str(current.get("survival_update_keywords") or ""),
        }
        if quellserver_ids is not None:
            ids = list(dict.fromkeys(part for part in re.split(r"[,\s]+", quellserver_ids.strip()) if part))
            if len(ids) > 10 or any(not re.fullmatch(r"\d{15,22}", value) for value in ids):
                await interaction.response.send_message("❌ Ungültige Quellserver-ID.", ephemeral=True)
                return
            data["allowed_source_guild_ids"] = ",".join(ids)
        for field, value in (
            ("updates_target_channel_id", updates_zielkanal),
            ("survival_events_target_channel_id", survival_zielkanal),
            ("cc_events_role_id", events_rolle),
            ("survival_role_id", survival_rolle),
        ):
            if value is not None:
                if value.guild.id != interaction.guild_id:
                    await interaction.response.send_message("❌ Kanal oder Rolle gehört nicht zu diesem Server.", ephemeral=True)
                    return
                data[field] = str(value.id)
        for field, value in (
            ("updates_source_channel_id", updates_quellkanal_id),
            ("survival_events_source_channel_id", survival_quellkanal_id),
        ):
            if value is not None:
                if value and not re.fullmatch(r"\d{15,22}", value):
                    await interaction.response.send_message("❌ Ungültige ursprüngliche Kanal-ID.", ephemeral=True)
                    return
                data[field] = value or None
        if event_suchwoerter is not None:
            data["world_event_keywords"] = "\n".join(part.strip() for part in event_suchwoerter.split(",") if part.strip())
        if survival_suchwoerter is not None:
            data["survival_update_keywords"] = "\n".join(part.strip() for part in survival_suchwoerter.split(",") if part.strip())
        if aktiv is not None:
            data["enabled"] = aktiv
        if data["enabled"] and not data["allowed_source_guild_ids"]:
            await interaction.response.send_message("❌ Zum Aktivieren ist eine Quellserver-ID erforderlich.", ephemeral=True)
            return
        if data["enabled"] and not any(data.get(field) for field in (
            "updates_source_channel_id", "updates_target_channel_id",
            "survival_events_source_channel_id", "survival_events_target_channel_id",
        )):
            await interaction.response.send_message("❌ Zum Aktivieren ist mindestens ein Kanal erforderlich.", ephemeral=True)
            return
        if (data["updates_target_channel_id"] and data["updates_target_channel_id"] == data["survival_events_target_channel_id"]
                and not (data["updates_source_channel_id"] and data["survival_events_source_channel_id"])):
            await interaction.response.send_message(
                "❌ Bei gemeinsamem Zielkanal sind beide ursprünglichen Kanal-IDs nötig.", ephemeral=True,
            )
            return
        try:
            await asyncio.to_thread(_save_config, data)
            self._cache.pop(server_id, None)
        except Exception as exc:
            logger.error("CC-Setup konnte Konfiguration nicht speichern: %s", exc)
            await interaction.response.send_message("❌ Speichern fehlgeschlagen.", ephemeral=True)
            return
        await interaction.response.send_message("✅ CC-Ankündigungen gespeichert.", ephemeral=True)

    async def _config(self, server_id: str) -> dict | None:
        cached = self._cache.get(server_id)
        now = time.monotonic()
        if cached and now - cached[0] < 60:
            return cached[1]
        try:
            config = await asyncio.to_thread(_read_config, server_id)
        except Exception as exc:
            logger.error("CC-Ankündigungs-Konfiguration konnte nicht geladen werden: %s", exc)
            config = None
        self._cache[server_id] = (now, config)
        return config

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if not message.guild or not message.flags.is_crossposted or not message.reference:
            return
        origin_guild_id = str(message.reference.guild_id or "")
        origin_channel_id = str(message.reference.channel_id or "")
        if not origin_guild_id or not origin_channel_id:
            return

        server_id = str(message.guild.id)
        config = await self._config(server_id)
        if not config or not config.get("enabled"):
            return
        allowed_guilds = {value.strip() for value in str(config.get("allowed_source_guild_ids") or "").split(",")}
        if origin_guild_id not in allowed_guilds:
            return

        destination_channel_id = str(message.channel.id)
        is_updates = _matches_channel(config, "updates", origin_channel_id, destination_channel_id)
        is_survival = _matches_channel(config, "survival_events", origin_channel_id, destination_channel_id)
        if not is_updates and not is_survival:
            return
        source_message_id = str(message.reference.message_id or message.id)
        if not await asyncio.to_thread(_claim, server_id, source_message_id):
            return

        pinged = False
        try:
            text = _searchable_text(message)
            event_keywords = _keywords(config.get("world_event_keywords"))
            survival_keywords = _keywords(config.get("survival_update_keywords"))
            role_id = None
            if any(word in text for word in event_keywords):
                role_id = config.get("cc_events_role_id")
            elif is_survival:
                role_id = config.get("survival_role_id")
            elif is_updates and any(word in text for word in survival_keywords):
                role_id = config.get("survival_role_id")
            else:
                logger.warning("CC-Crosspost %s aus Server %s ohne sichere Zuordnung; kein Ping.", message.id, origin_guild_id)

            if role_id:
                try:
                    role = message.guild.get_role(int(role_id))
                except (TypeError, ValueError):
                    role = None
                if role:
                    await message.channel.send(
                        role.mention,
                        allowed_mentions=discord.AllowedMentions(
                            everyone=False, users=False, roles=[role], replied_user=False,
                        ),
                    )
                    pinged = True
                else:
                    logger.warning("CC-Ping-Rolle %s existiert im Zielserver %s nicht.", role_id, server_id)
        except Exception as exc:
            if not pinged:
                try:
                    await asyncio.to_thread(_release, server_id, source_message_id)
                except Exception:
                    pass
            logger.error("CC-Crosspost %s konnte nicht verarbeitet werden: %s", message.id, exc)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CCAnnouncementCog(bot))
