"""Private voice channels with an in-channel waiting state."""

import asyncio
from datetime import datetime, timezone

import discord

from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger
from bot.utils.status_nicknames import sync_status_nickname

logger = get_logger("voice.wait")


def _state(server_id, user_id):
    rows = (get_service_supabase().table("voice_wait_states").select("*")
            .eq("server_id", str(server_id)).eq("user_id", str(user_id)).execute().data)
    return rows[0] if rows else None


def _save(state):
    get_service_supabase().table("voice_wait_states").upsert(state).execute()


def _delete(state):
    (get_service_supabase().table("voice_wait_states").delete()
     .eq("server_id", state["server_id"]).eq("user_id", state["user_id"]).execute())


def _set_message(state, message_id):
    (get_service_supabase().table("voice_wait_states")
     .update({"request_message_id": str(message_id)})
     .eq("server_id", state["server_id"]).eq("user_id", state["user_id"]).execute())


def _inactive(state):
    (get_service_supabase().table("voice_wait_states")
     .update({"active": False, "request_message_id": None})
     .eq("server_id", state["server_id"]).eq("user_id", state["user_id"]).execute())


def _states(server_id):
    return (get_service_supabase().table("voice_wait_states").select("*")
            .eq("server_id", str(server_id)).execute().data or [])


def channel_waiters(server_id, channel_id):
    return (get_service_supabase().table("voice_wait_states").select("user_id,created_at")
            .eq("server_id", str(server_id)).eq("channel_id", str(channel_id))
            .eq("active", True).order("created_at").execute().data or [])


def _request_state(server_id, channel_id, message_id):
    rows = (get_service_supabase().table("voice_wait_states").select("*")
            .eq("server_id", str(server_id)).eq("channel_id", str(channel_id))
            .eq("request_message_id", str(message_id)).eq("active", True).execute().data)
    return rows[0] if rows else None


def restore_flags(state):
    """Only undo server flags that were clear before the bot restricted the member."""
    flags = {}
    if not state["was_muted"]:
        flags["mute"] = False
    if not state["was_deafened"]:
        flags["deafen"] = False
    return flags


class InlineWaitingRoom:
    def __init__(self):
        from . import cog
        self.voice = cog
        self.locks = {}

    def lock(self, guild_id, user_id):
        return self.locks.setdefault((guild_id, user_id), asyncio.Lock())

    async def restore(self, member, state):
        if not member.voice or not member.voice.channel:
            return False
        flags = restore_flags(state)
        try:
            if flags:
                await member.edit(**flags, reason="Voice Creator - Wartebeschränkung aufgehoben")
        except discord.HTTPException:
            logger.exception("Voice-Status konnte nicht wiederhergestellt werden: %s", member.id)
            return False
        await asyncio.to_thread(_inactive, state)
        await sync_status_nickname(member, waiting=False)
        await asyncio.to_thread(_delete, state)
        return True

    async def close_message(self, guild, state, text):
        channel = guild.get_channel(int(state["channel_id"]))
        if not channel or not state.get("request_message_id"):
            return
        try:
            message = await channel.fetch_message(int(state["request_message_id"]))
            await message.edit(content=text, embed=None, view=None)
        except discord.HTTPException:
            logger.warning("Voice-Anfrage konnte nicht aktualisiert werden.")

    async def post_request(self, member, state):
        channel = member.guild.get_channel(int(state["channel_id"]))
        if not channel:
            return
        try:
            message = await channel.send(
                embed=discord.Embed(
                    title="Beitrittsanfrage",
                    description=f"{member.mention} wartet im Kanal. Bis zur Freigabe ist die Person stumm und hört nichts.",
                    color=discord.Color.orange(),
                ),
                view=InlineRequestView(self),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            state["request_message_id"] = str(message.id)
            await asyncio.to_thread(_set_message, state, message.id)
        except discord.HTTPException:
            logger.exception("Voice-Anfrage konnte nicht gesendet werden.")

    async def channel_changed(self, member, before, after):
        if before.channel == after.channel:
            return
        guild = member.guild
        async with self.lock(guild.id, member.id):
            state = await asyncio.to_thread(_state, guild.id, member.id)
            original_flags = None
            if state:
                if after.channel and str(after.channel.id) == state["channel_id"] and state["active"]:
                    return
                await self.close_message(guild, state, "Anfrage beendet.")
                if after.channel:
                    if not await self.restore(member, state):
                        return
                    original_flags = (state["was_muted"], state["was_deafened"])
                else:
                    await asyncio.to_thread(_inactive, state)
                    await sync_status_nickname(member, waiting=False)
                    return
            if not after.channel:
                return
            if not member.voice or member.voice.channel != after.channel:
                return
            row = await asyncio.to_thread(self.voice._get_vc_by_main, str(after.channel.id))
            if not row or row.get("is_open", True):
                return
            cfg = await asyncio.to_thread(self.voice._get_config, str(guild.id))
            if not cfg or member.bot or self.voice._can_manage(member, row, cfg):
                return
            uid = str(member.id)
            if self.voice._is_banned(row, uid) or self.voice._is_rejected(row, uid):
                try:
                    await member.move_to(None, reason="Voice Creator - Zugang gesperrt")
                except discord.HTTPException:
                    logger.exception("Gesperrtes Mitglied konnte nicht entfernt werden.")
                return
            if self.voice._has_access_role(member, row):
                return
            if uid in self.voice._whitelist_ids(row) and row.get("access_role_id"):
                if await self.voice._grant_access(guild, member, row["access_role_id"]):
                    return
            state = {
                "server_id": str(guild.id), "user_id": uid, "channel_id": str(after.channel.id),
                "was_muted": original_flags[0] if original_flags else bool(after.mute),
                "was_deafened": original_flags[1] if original_flags else bool(after.deaf),
                "active": True, "request_message_id": None,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                await asyncio.to_thread(_save, state)
                await member.edit(mute=True, deafen=True, reason="Voice Creator - wartet auf Freigabe")
            except Exception:
                logger.exception("Wartebeschränkung konnte nicht gesetzt werden.")
                # Disconnect rather than leave an unrestricted listener in a private channel.
                try:
                    await member.move_to(None, reason="Voice Creator - Wartebeschränkung fehlgeschlagen")
                except discord.HTTPException:
                    logger.exception("Mitglied konnte nicht getrennt werden.")
                return
            await sync_status_nickname(member, waiting=True)
            await self.post_request(member, state)

    async def release_member(self, member, channel_id):
        async with self.lock(member.guild.id, member.id):
            state = await asyncio.to_thread(_state, member.guild.id, member.id)
            if not state or not state["active"] or state["channel_id"] != str(channel_id):
                return
            if await self.restore(member, state):
                await self.close_message(member.guild, state, f"{member.display_name} wurde freigegeben.")
                await self.voice._refresh_voice_panel(member.guild, channel_id)

    async def decide(self, interaction, accept):
        if not interaction.guild or not interaction.channel_id or not interaction.message:
            await interaction.response.send_message("Anfrage nicht gefunden.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        state = await asyncio.to_thread(_request_state, guild.id, interaction.channel_id, interaction.message.id)
        if not state:
            await interaction.followup.send("Diese Anfrage ist nicht mehr aktiv.", ephemeral=True)
            return
        async with self.lock(guild.id, int(state["user_id"])):
            state = await asyncio.to_thread(_request_state, guild.id, interaction.channel_id, interaction.message.id)
            row = await asyncio.to_thread(self.voice._get_vc_by_main, str(interaction.channel_id))
            cfg = await asyncio.to_thread(self.voice._get_config, str(guild.id))
            if not state or not row or not cfg or not self.voice._can_manage(interaction.user, row, cfg):
                await interaction.followup.send("Anfrage beendet oder keine Berechtigung.", ephemeral=True)
                return
            member = guild.get_member(int(state["user_id"]))
            if not member or not member.voice or not member.voice.channel or str(member.voice.channel.id) != state["channel_id"]:
                await interaction.followup.send("Das Mitglied ist nicht mehr im Kanal.", ephemeral=True)
                return
            if accept:
                if (row.get("is_open", True) or self.voice._is_banned(row, state["user_id"])
                        or not row.get("access_role_id")
                        or not await self.voice._grant_access(guild, member, row["access_role_id"])):
                    await interaction.followup.send("Zugang konnte nicht gewährt werden.", ephemeral=True)
                    return
                if not await self.restore(member, state):
                    await interaction.followup.send("Voice-Status konnte nicht wiederhergestellt werden.", ephemeral=True)
                    return
                await self.close_message(guild, state, f"{member.display_name} wurde angenommen.")
            else:
                duration = self.voice._get_reject_duration(row)
                if duration > 0:
                    await asyncio.to_thread(self.voice._add_reject, row["id"], row, state["user_id"], duration)
                await self.close_message(guild, state, f"{member.display_name} wurde abgelehnt.")
                try:
                    await member.move_to(None, reason="Voice Creator - Anfrage abgelehnt")
                except discord.HTTPException:
                    await interaction.followup.send("Trennen fehlgeschlagen.", ephemeral=True)
                    return
                await asyncio.to_thread(_inactive, state)
                await sync_status_nickname(member, waiting=False)
            await self.voice._refresh_voice_panel(guild, interaction.channel_id)
            await interaction.followup.send("Anfrage bearbeitet.", ephemeral=True)

    async def recover(self, guild):
        for state in await asyncio.to_thread(_states, guild.id):
            member = guild.get_member(int(state["user_id"]))
            if not member or not member.voice or not member.voice.channel:
                if state["active"]:
                    await self.close_message(guild, state, "Anfrage beendet.")
                    state.update(active=False, request_message_id=None)
                    await asyncio.to_thread(_save, state)
                if member:
                    await sync_status_nickname(member, waiting=False)
                continue
            if not state["active"] or str(member.voice.channel.id) != state["channel_id"]:
                await self.restore(member, state)
                continue
            row = await asyncio.to_thread(self.voice._get_vc_by_main, state["channel_id"])
            if not row or row.get("is_open", True):
                await self.restore(member, state)
                await self.close_message(guild, state, "Anfrage beendet.")
                continue
            cfg = await asyncio.to_thread(self.voice._get_config, str(guild.id))
            if (self.voice._has_access_role(member, row)
                    or (cfg and self.voice._can_manage(member, row, cfg))):
                if await self.restore(member, state):
                    await self.close_message(guild, state, "Zugang freigegeben.")
                continue
            try:
                await member.edit(mute=True, deafen=True, reason="Voice Creator - Wartezustand wiederherstellen")
                await sync_status_nickname(member, waiting=True)
                if not state.get("request_message_id"):
                    await self.post_request(member, state)
            except discord.HTTPException:
                logger.exception("Wartezustand konnte nicht wiederhergestellt werden.")

        # Members may have joined while the bot was offline.
        from types import SimpleNamespace
        for row in await asyncio.to_thread(self.voice._get_all_vcs, str(guild.id)):
            if row.get("is_open", True):
                continue
            channel = guild.get_channel(int(row["main_channel_id"]))
            if channel:
                for member in list(channel.members):
                    if member.voice and member.voice.channel == channel:
                        await self.channel_changed(member, SimpleNamespace(channel=None), member.voice)

    async def release_channel(self, guild, channel_id):
        for state in await asyncio.to_thread(_states, guild.id):
            if state["channel_id"] != str(channel_id) or not state["active"]:
                continue
            member = guild.get_member(int(state["user_id"]))
            await self.close_message(guild, state, "Kanal ist wieder öffentlich.")
            if member and member.voice and member.voice.channel:
                await self.restore(member, state)
            else:
                await asyncio.to_thread(_inactive, state)
                if member:
                    await sync_status_nickname(member, waiting=False)

    async def toggle_private(self, interaction):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message("Nur auf einem Server verfügbar.", ephemeral=True)
            return
        channel_id = str(interaction.channel_id)
        async with self.voice._get_toggle_lock(channel_id):
            cfg = await asyncio.to_thread(self.voice._get_config, str(guild.id))
            row = await asyncio.to_thread(self.voice._get_vc_by_main, channel_id)
            if not cfg or not row or not self.voice._can_manage(interaction.user, row, cfg):
                await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            channel = guild.get_channel(int(channel_id))
            if not channel:
                await interaction.followup.send("Kanal nicht gefunden.", ephemeral=True)
                return
            if row.get("is_open", True):
                perms = guild.me.guild_permissions
                if not (perms.mute_members and perms.deafen_members and perms.move_members):
                    await interaction.followup.send(
                        "Der Bot benötigt Mitglieder stummschalten, taubschalten und verschieben.", ephemeral=True
                    )
                    return
                role = await self.voice._create_access_role(guild, channel.name)
                if not role:
                    await interaction.followup.send("Zugangsrolle konnte nicht erstellt werden.", ephemeral=True)
                    return
                overwrites = {
                    guild.default_role: discord.PermissionOverwrite(
                        view_channel=True, connect=True, speak=False, send_messages=False
                    ),
                    role: discord.PermissionOverwrite(
                        view_channel=True, connect=True, speak=True, send_messages=True
                    ),
                    guild.me: discord.PermissionOverwrite(
                        view_channel=True, connect=True, speak=True, send_messages=True,
                        move_members=True, manage_channels=True
                    ),
                }
                owner = guild.get_member(int(row["owner_id"]))
                if owner:
                    overwrites[owner] = discord.PermissionOverwrite(
                        view_channel=True, connect=True, speak=True, send_messages=True,
                        move_members=True, manage_channels=True
                    )
                for rid in self.voice._parse_role_ids(cfg.get("allowed_role_ids", "")):
                    team_role = guild.get_role(int(rid))
                    if team_role:
                        overwrites[team_role] = discord.PermissionOverwrite(
                            view_channel=True, connect=True, speak=True, send_messages=True, move_members=True
                        )
                try:
                    await channel.edit(overwrites=overwrites, sync_permissions=False)
                except discord.HTTPException:
                    await self.voice._delete_access_role(guild, str(role.id))
                    await interaction.followup.send("Kanalrechte konnten nicht geändert werden.", ephemeral=True)
                    return
                await asyncio.to_thread(self.voice._update_vc, row["id"], {
                    "is_open": False, "access_role_id": str(role.id), "wait_channel_id": None, "user_limit": 0
                })
                for member in channel.members:
                    if not member.bot and not self.voice._is_banned(row, str(member.id)):
                        await self.voice._grant_access(guild, member, str(role.id))
                for uid in self.voice._whitelist_ids(row):
                    member = guild.get_member(int(uid))
                    if member and not self.voice._is_banned(row, uid):
                        await self.voice._grant_access(guild, member, str(role.id))
                message = "Kanal ist privat. Neue Mitglieder warten direkt im Kanal auf Freigabe."
            else:
                try:
                    await channel.set_permissions(guild.default_role, view_channel=True, connect=True,
                                                  speak=True, send_messages=True)
                except discord.HTTPException:
                    await interaction.followup.send("Kanalrechte konnten nicht geändert werden.", ephemeral=True)
                    return
                await asyncio.to_thread(self.voice._update_vc, row["id"], {
                    "is_open": True, "access_role_id": None, "wait_channel_id": None
                })
                await self.release_channel(guild, channel_id)
                if row.get("wait_channel_id"):
                    wait = guild.get_channel(int(row["wait_channel_id"]))
                    if wait:
                        try:
                            await wait.delete(reason="Voice Creator - alter Warteraum")
                        except discord.HTTPException:
                            logger.warning("Alter Warteraum konnte nicht gelöscht werden: %s", wait.id)
                await self.voice._delete_access_role(guild, row.get("access_role_id"))
                message = "Kanal ist öffentlich."
            fresh = await asyncio.to_thread(self.voice._get_vc_by_main, channel_id)
            if fresh:
                await self.voice.VoicePanelView()._refresh_panel(interaction, fresh)
            await interaction.followup.send(message, ephemeral=True)

    async def migrate_legacy(self, guild):
        for row in await asyncio.to_thread(self.voice._get_all_vcs, str(guild.id)):
            if row.get("is_open", True) or not row.get("wait_channel_id"):
                continue
            channel = guild.get_channel(int(row["main_channel_id"]))
            wait = guild.get_channel(int(row["wait_channel_id"]))
            if not channel:
                continue
            try:
                default = channel.overwrites_for(guild.default_role)
                default.connect, default.speak, default.send_messages = True, False, False
                await channel.set_permissions(guild.default_role, overwrite=default)
                for target, overwrite in list(channel.overwrites.items()):
                    if target == guild.default_role:
                        continue
                    if overwrite.connect is True:
                        overwrite.speak, overwrite.send_messages = True, True
                        await channel.set_permissions(target, overwrite=overwrite)
                if wait:
                    for member in list(wait.members):
                        await member.move_to(channel, reason="Voice Creator - Warteraum zusammengeführt")
                    await wait.delete(reason="Voice Creator - alter Warteraum")
                await asyncio.to_thread(self.voice._update_vc, row["id"], {"wait_channel_id": None})
            except discord.HTTPException:
                logger.exception("Alter Warteraum konnte nicht migriert werden: %s", row["id"])


class InlineRequestView(discord.ui.View):
    def __init__(self, manager):
        super().__init__(timeout=None)
        self.manager = manager

    @discord.ui.button(label="Annehmen", style=discord.ButtonStyle.success, custom_id="voice_inline_accept")
    async def accept(self, interaction, button):
        await self.manager.decide(interaction, True)

    @discord.ui.button(label="Ablehnen", style=discord.ButtonStyle.danger, custom_id="voice_inline_deny")
    async def deny(self, interaction, button):
        await self.manager.decide(interaction, False)
