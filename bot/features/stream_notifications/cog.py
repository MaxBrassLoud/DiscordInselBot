"""Reliable Twitch and YouTube live notifications.

Workflow:
1. An administrator configures a channel and optional roles.
2. They add an external channel directly or link a Discord member via opt-in DM.
3. The checker persists transitions, assigns/removes only roles it owns and
   sends exactly one alert for every offline -> live transition.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import re
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import discord
from discord import app_commands
from discord.ext import commands, tasks

from bot.utils.logger import get_logger
from bot.utils.permissions import has_command_rights

from .detector import StreamDetector
from .manager import StreamAccountManager
from .service import (
    activate_account,
    attach_recording,
    deactivate_account,
    handle_live_transition,
    handle_offline_transition,
    reconcile_live_members,
    refresh_live_message,
    set_alert_mode,
)
from .views import InvitationView

logger = get_logger("stream_notifications")

TWITCH_HOSTS = frozenset({"twitch.tv", "www.twitch.tv", "m.twitch.tv"})
YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com"})
TWITCH_LOGIN_RE = re.compile(r"^[a-zA-Z0-9_]{4,25}$")
YOUTUBE_HANDLE_RE = re.compile(r"^[a-zA-Z0-9._-]{3,100}$")
YOUTUBE_CHANNEL_RE = re.compile(r"^UC[a-zA-Z0-9_-]{20,}$")


def _split_stream_url(value: str):
    value = (value or "").strip()
    if not value:
        return None
    if "://" not in value:
        value = f"https://{value}"
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme.casefold() not in {"http", "https"} or not parsed.hostname:
        return None
    return parsed


def parse_stream_url(url: str) -> tuple[Optional[str], Optional[str]]:
    """Validate an actual Twitch/YouTube *channel* URL.

    Exact host matching prevents values such as ``evil.test/youtube.com/@x``
    from becoming a trusted channel. Video and clip URLs are intentionally not
    accepted because they cannot be polled as a channel.
    """
    parsed = _split_stream_url(url)
    if not parsed:
        return None, None
    host = parsed.hostname.casefold().rstrip(".")
    parts = [part for part in parsed.path.split("/") if part]
    if host in TWITCH_HOSTS and len(parts) == 1:
        login = parts[0]
        if (
            TWITCH_LOGIN_RE.fullmatch(login)
            and login.casefold() not in StreamDetector.INVALID_TWITCH_HANDLES
        ):
            return "twitch", login.casefold()
    if host in YOUTUBE_HOSTS:
        if len(parts) == 1 and parts[0].startswith("@"):
            handle = parts[0][1:]
            if YOUTUBE_HANDLE_RE.fullmatch(handle):
                return "youtube", handle.casefold()
        if len(parts) == 2 and parts[0] == "channel" and YOUTUBE_CHANNEL_RE.fullmatch(parts[1]):
            return "youtube", parts[1]
        if len(parts) == 2 and parts[0] in {"c", "user"} and YOUTUBE_HANDLE_RE.fullmatch(parts[1]):
            return "youtube", parts[1]
    return None, None


def canonical_stream_url(url: str, platform: str, account_id: str) -> str:
    """Store a safe canonical URL, including old YouTube custom URLs."""
    parsed = _split_stream_url(url)
    if parsed:
        host = parsed.hostname.casefold().rstrip(".")
        if platform == "youtube" and host in YOUTUBE_HOSTS and parsed.path.startswith(("/c/", "/user/")):
            return urlunsplit(("https", "www.youtube.com", parsed.path.rstrip("/"), "", ""))
    if platform == "twitch":
        return f"https://www.twitch.tv/{account_id}"
    if account_id.startswith("UC"):
        return f"https://www.youtube.com/channel/{account_id}"
    return f"https://www.youtube.com/@{account_id}"


def same_stream(platform: str, account_id: str, existing: dict[str, Any]) -> bool:
    if existing.get("platform") != platform:
        return False
    other = str(existing.get("account_id") or "")
    # YouTube channel IDs are case-sensitive; handles and Twitch logins are not.
    if platform == "youtube" and account_id.startswith("UC"):
        return other == account_id
    return other.casefold() == account_id.casefold()


def _format_role(role: Optional[discord.Role]) -> str:
    return role.mention if role else "nicht gesetzt"


class StreamAlertsCog(commands.Cog):
    CHECK_INTERVAL = 120
    CONCURRENT_CHECKS = 4
    RECORDING_RECHECK_INTERVAL = timedelta(minutes=10)
    RECORDING_RECHECK_WINDOW = timedelta(hours=24)

    streamalerts = app_commands.Group(
        name="streamalerts", description="Twitch- und YouTube-Alerts verwalten"
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._restored_invitations = False
        self._checking_account_ids: set[int] = set()
        self._checker_task.start()

    def cog_unload(self) -> None:
        self._checker_task.cancel()

    # Persistent invitation controls ---------------------------------------
    @commands.Cog.listener()
    async def on_ready(self) -> None:
        if self._restored_invitations:
            return
        self._restored_invitations = True
        try:
            pending = await asyncio.to_thread(StreamAccountManager.get_pending_invitations)
            restored = 0
            for account in pending:
                if await asyncio.to_thread(StreamAccountManager.is_expired, account):
                    await asyncio.to_thread(StreamAccountManager.update_account, account["id"], {
                        "invitation_status": "expired",
                        "invitation_token": None,
                    })
                    continue
                self.bot.add_view(InvitationView(account["id"], StreamAccountManager, self.bot))
                restored += 1
            logger.info("[stream] %s persistente Einladungen wiederhergestellt", restored)
        except Exception:
            logger.exception("[stream] Einladungen konnten nicht wiederhergestellt werden")

    # Setup -----------------------------------------------------------------
    @streamalerts.command(name="setup", description="Konfiguriere die Stream-Benachrichtigungen")
    @app_commands.describe(
        alert_channel="Kanal für öffentliche Live-Alerts",
        mention_role="Optionale Rolle, die bei einem Alert gepingt wird",
        streamer_role="Optionale permanente Rolle für verifizierte Streamer",
        live_role="Optionale Rolle, die nur während eines Live-Streams gilt",
        log_channel="Optionaler Team-Log für Einladungen",
    )
    async def setup_cmd(
        self,
        interaction: discord.Interaction,
        alert_channel: discord.TextChannel,
        mention_role: Optional[discord.Role] = None,
        streamer_role: Optional[discord.Role] = None,
        live_role: Optional[discord.Role] = None,
        log_channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        await self._save_setup(
            interaction, alert_channel, mention_role, streamer_role, live_role, log_channel
        )

    @streamalerts.command(name="bearbeiten", description="Ändere die Stream-Alert-Konfiguration")
    @app_commands.describe(
        alert_channel="Kanal für öffentliche Live-Alerts",
        mention_role="Optionale Rolle, die bei einem Alert gepingt wird",
        streamer_role="Optionale permanente Rolle für verifizierte Streamer",
        live_role="Optionale Rolle, die nur während eines Live-Streams gilt",
        log_channel="Optionaler Team-Log für Einladungen",
    )
    async def edit_setup_cmd(
        self,
        interaction: discord.Interaction,
        alert_channel: discord.TextChannel,
        mention_role: Optional[discord.Role] = None,
        streamer_role: Optional[discord.Role] = None,
        live_role: Optional[discord.Role] = None,
        log_channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        await self._save_setup(
            interaction, alert_channel, mention_role, streamer_role, live_role, log_channel
        )

    async def _save_setup(
        self,
        interaction: discord.Interaction,
        alert_channel: discord.TextChannel,
        mention_role: Optional[discord.Role],
        streamer_role: Optional[discord.Role],
        live_role: Optional[discord.Role],
        log_channel: Optional[discord.TextChannel],
    ) -> None:
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message("Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        bot_member = guild.me
        for role in (streamer_role, live_role):
            from bot.utils.role_assignment import can_configure_role
            if role and not can_configure_role(interaction.user, role):
                await interaction.response.send_message(
                    "Diese Rolle darfst du nicht automatisch vergeben lassen.", ephemeral=True)
                return
            if role and bot_member and role >= bot_member.top_role:
                await interaction.response.send_message(
                    f"{role.mention} steht mindestens so hoch wie die Bot-Rolle. "
                    "Bitte setze die Bot-Rolle darüber.",
                    ephemeral=True,
                )
                return
        role_ids = [role.id for role in (mention_role, streamer_role, live_role) if role]
        if len(role_ids) != len(set(role_ids)):
            await interaction.response.send_message(
                "Benachrichtigungs-, Streamer- und Live-Rolle müssen unterschiedlich sein.",
                ephemeral=True,
            )
            return

        current = await asyncio.to_thread(StreamAccountManager.get_config, str(guild.id))
        fields = {
            "channel_id": str(alert_channel.id),
            "enabled": current.get("enabled", True),
        }
        # Omitting an optional role while editing preserves the current setup.
        for key, value in (
            ("mention_role_id", mention_role),
            ("streamer_role_id", streamer_role),
            ("live_role_id", live_role),
            ("log_channel_id", log_channel),
        ):
            if value is not None:
                fields[key] = str(value.id)
            elif key not in current:
                fields[key] = None

        saved = await asyncio.to_thread(StreamAccountManager.upsert_config, str(guild.id), fields)
        if not saved:
            await interaction.response.send_message("Die Konfiguration konnte nicht gespeichert werden.", ephemeral=True)
            return
        config = {**current, **fields}
        embed = discord.Embed(title="✅ Stream-Notifier eingerichtet", color=discord.Color.green())
        embed.add_field(name="Alert-Kanal", value=alert_channel.mention, inline=False)
        embed.add_field(name="Ping-Rolle", value=_format_role(mention_role) if mention_role else (f"<@&{config['mention_role_id']}>" if config.get("mention_role_id") else "nicht gesetzt"), inline=True)
        embed.add_field(name="Streamer-Rolle", value=_format_role(streamer_role) if streamer_role else (f"<@&{config['streamer_role_id']}>" if config.get("streamer_role_id") else "nicht gesetzt"), inline=True)
        embed.add_field(name="Live-Rolle", value=_format_role(live_role) if live_role else (f"<@&{config['live_role_id']}>" if config.get("live_role_id") else "nicht gesetzt"), inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # Account lifecycle -----------------------------------------------------
    @streamalerts.command(name="add", description="Füge einen Twitch- oder YouTube-Kanal hinzu")
    @app_commands.describe(
        url="Kanal-URL, z. B. https://twitch.tv/name oder https://youtube.com/@name",
        user="Optional: Mitglied, das die Streamer-/Live-Rollen erhält",
        alert="Öffentlichen Live-Alert senden",
        alert_channel="Optionaler abweichender Alert-Kanal für diesen Account",
    )
    async def add_cmd(
        self,
        interaction: discord.Interaction,
        url: str,
        user: Optional[discord.Member] = None,
        alert: bool = True,
        alert_channel: Optional[discord.TextChannel] = None,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        platform, account_id = parse_stream_url(url)
        if not platform or not account_id:
            await interaction.followup.send(
                "Ungültige Kanal-URL. Erlaubt sind Twitch-Kanäle sowie YouTube-Handles, "
                "`/channel/…`, `/c/…` und `/user/…`.",
                ephemeral=True,
            )
            return
        config = await asyncio.to_thread(StreamAccountManager.get_config, str(interaction.guild_id))
        if not alert_channel and not config.get("channel_id"):
            await interaction.followup.send(
                "Lege zuerst mit `/streamalerts setup` einen Alert-Kanal fest.", ephemeral=True
            )
            return
        accounts = await asyncio.to_thread(StreamAccountManager.list_accounts, str(interaction.guild_id))
        if any(same_stream(platform, account_id, existing) for existing in accounts):
            await interaction.followup.send("Dieser Kanal ist bereits eingetragen.", ephemeral=True)
            return

        source_url = canonical_stream_url(url, platform, account_id)
        account = await asyncio.to_thread(
            StreamAccountManager.create_account,
            guild_id=str(interaction.guild_id),
            platform=platform,
            account_id=account_id,
            account_name=account_id,
            stream_url=source_url,
            discord_user_id=str(user.id) if user else None,
            alert_enabled=alert,
            alert_channel_id=str(alert_channel.id) if alert_channel else None,
            added_by=str(interaction.user.id),
        )
        if not account:
            await interaction.followup.send(
                "Der Account konnte nicht gespeichert werden. Prüfe, ob die Stream-Notifier-Migration ausgeführt wurde.",
                ephemeral=True,
            )
            return

        invitation_text = "Direkt aktiv – der Kanal wird ab dem nächsten Lauf geprüft."
        if user:
            self.bot.add_view(InvitationView(account["id"], StreamAccountManager, self.bot))
            sent = await self._send_invitation(account, user)
            invitation_text = "Einladung per DM gesendet." if sent else "DM nicht zustellbar – nutze `/streamalerts resend`."
        embed = discord.Embed(title="✅ Stream-Kanal hinzugefügt", color=discord.Color.green())
        embed.add_field(name="ID", value=f"`{account['id']}`", inline=True)
        embed.add_field(name="Plattform", value=platform.title(), inline=True)
        embed.add_field(name="Account", value=f"[`{account_id}`]({source_url})", inline=True)
        embed.add_field(name="Öffentlicher Alert", value="an" if alert else "aus", inline=True)
        embed.add_field(name="Verknüpft", value=user.mention if user else "kein Discord-Mitglied", inline=True)
        embed.add_field(name="Aktivierung", value=invitation_text, inline=False)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @streamalerts.command(name="edit", description="Bearbeite einen registrierten Stream-Kanal")
    @app_commands.describe(
        account_id="ID aus /streamalerts list",
        url="Neue Kanal-URL",
        user="Neues verknüpftes Mitglied (erhält eine Einladung)",
        alert="Öffentlichen Live-Alert ein-/ausschalten",
        alert_channel="Abweichender Alert-Kanal",
        remove_user="Discord-Verknüpfung entfernen und direkt aktivieren",
    )
    async def edit_cmd(
        self,
        interaction: discord.Interaction,
        account_id: int,
        url: Optional[str] = None,
        user: Optional[discord.Member] = None,
        alert: Optional[bool] = None,
        alert_channel: Optional[discord.TextChannel] = None,
        remove_user: bool = False,
    ) -> None:
        if not await self._require_admin(interaction):
            return
        if user and remove_user:
            await interaction.response.send_message("`user` und `remove_user` können nicht zusammen verwendet werden.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        account = await self._account_for_guild(account_id, interaction.guild_id)
        if not account:
            await interaction.followup.send("Dieser Account wurde auf diesem Server nicht gefunden.", ephemeral=True)
            return
        updates: dict[str, Any] = {}
        user_changed = False
        if url:
            platform, new_id = parse_stream_url(url)
            if not platform or not new_id:
                await interaction.followup.send("Ungültige Kanal-URL.", ephemeral=True)
                return
            others = await asyncio.to_thread(StreamAccountManager.list_accounts, str(interaction.guild_id))
            if any(other["id"] != account_id and same_stream(platform, new_id, other) for other in others):
                await interaction.followup.send("Diese Kanal-URL ist bereits registriert.", ephemeral=True)
                return
            updates.update({
                "platform": platform,
                "account_id": new_id,
                "account_name": new_id,
                "stream_url": canonical_stream_url(url, platform, new_id),
                "is_live": False,
                "live_since": None,
            })
            if account.get("is_live"):
                await handle_offline_transition(self.bot, account)
        if alert is not None:
            updates["alert_enabled"] = alert
        if alert_channel:
            updates["channel_id"] = str(alert_channel.id)
        if user and str(user.id) != str(account.get("discord_user_id")):
            await deactivate_account(self.bot, account)
            updates.update({
                "discord_user_id": str(user.id),
                "invitation_status": "pending",
                "invitation_token": None,
                "invitation_expires_at": None,
                "streamer_role_given": False,
                "live_role_given": False,
            })
            user_changed = True
        elif remove_user and account.get("discord_user_id"):
            await deactivate_account(self.bot, account)
            updates.update({
                "discord_user_id": None,
                "invitation_status": "accepted",
                "invitation_token": None,
                "invitation_expires_at": None,
                "streamer_role_given": False,
                "live_role_given": False,
            })
            user_changed = True
        if not updates:
            await interaction.followup.send("Keine Änderung angegeben.", ephemeral=True)
            return
        if not await asyncio.to_thread(StreamAccountManager.update_account, account_id, updates):
            await interaction.followup.send("Die Änderungen konnten nicht gespeichert werden.", ephemeral=True)
            return

        updated = await asyncio.to_thread(StreamAccountManager.get_account, account_id)
        extra = ""
        if user:
            token = await asyncio.to_thread(StreamAccountManager.issue_new_invitation_token, account_id)
            if token and updated:
                self.bot.add_view(InvitationView(account_id, StreamAccountManager, self.bot))
                sent = await self._send_invitation(updated, user)
                extra = "Neue Einladung per DM gesendet." if sent else "Neue Einladung erstellt, aber die DM ist blockiert."
        elif alert is not None and updated and updated.get("invitation_status") == "accepted":
            await set_alert_mode(self.bot, updated, alert)
        elif user_changed and remove_user:
            extra = "Discord-Verknüpfung entfernt; der externe Kanal bleibt aktiv."

        await interaction.followup.send(
            f"✅ Account `{account_id}` aktualisiert. {extra}".rstrip(), ephemeral=True
        )

    @streamalerts.command(name="remove", description="Entferne einen Stream-Kanal")
    @app_commands.describe(account_id="ID aus /streamalerts list")
    async def remove_cmd(self, interaction: discord.Interaction, account_id: int) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        account = await self._account_for_guild(account_id, interaction.guild_id)
        if not account:
            await interaction.followup.send("Dieser Account wurde auf diesem Server nicht gefunden.", ephemeral=True)
            return
        await deactivate_account(self.bot, account)
        deleted = await asyncio.to_thread(StreamAccountManager.delete_account, account_id)
        await interaction.followup.send(
            "✅ Stream-Kanal entfernt; zugehörige Rollen wurden geprüft." if deleted else "Der Account konnte nicht gelöscht werden.",
            ephemeral=True,
        )

    @streamalerts.command(name="toggle", description="Pausiere oder aktiviere die Prüfung eines Stream-Kanals")
    @app_commands.describe(
        account_id="ID aus /streamalerts list",
        active="True startet die Prüfung, False pausiert sie und entfernt die Live-Rolle",
    )
    async def toggle_cmd(
        self, interaction: discord.Interaction, account_id: int, active: bool
    ) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        account = await self._account_for_guild(account_id, interaction.guild_id)
        if not account:
            await interaction.followup.send("Dieser Account wurde auf diesem Server nicht gefunden.", ephemeral=True)
            return
        if not active and account.get("is_live"):
            await handle_offline_transition(self.bot, account)
        ok = await asyncio.to_thread(StreamAccountManager.update_account, account_id, {
            "enabled": active,
            "is_live": False if not active else bool(account.get("is_live")),
        })
        await interaction.followup.send(
            ("✅ Prüfung aktiviert." if active else "⏸️ Prüfung pausiert; die Live-Rolle wurde entfernt.")
            if ok else "Die Änderung konnte nicht gespeichert werden.",
            ephemeral=True,
        )

    # Status and diagnostics ------------------------------------------------
    @streamalerts.command(name="list", description="Liste alle Stream-Kanäle dieses Servers")
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        accounts = await asyncio.to_thread(StreamAccountManager.list_accounts, str(interaction.guild_id))
        if not accounts:
            await interaction.followup.send("Noch keine Stream-Kanäle registriert.", ephemeral=True)
            return
        embed = discord.Embed(
            title=f"📺 Stream-Kanäle – {interaction.guild.name}",
            description=f"{len(accounts)} registriert",
            color=discord.Color.blurple(),
        )
        icons = {"accepted": "✅", "pending": "⏳", "declined": "❌", "expired": "⌛"}
        for account in accounts[:25]:
            state = "🔴 live" if account.get("is_live") else "⚫ offline"
            invitation = icons.get(account.get("invitation_status"), "➖")
            visibility = "Alert" if account.get("alert_enabled") is not False else "ohne Alert"
            tracker = "pausiert" if account.get("enabled", True) is False else "aktiv"
            linked = f"<@{account['discord_user_id']}>" if account.get("discord_user_id") else "extern"
            link = account.get("stream_url") or StreamDetector.build_url(account["platform"], account["account_id"])
            name = f"{state} · #{account['id']} · {account['platform'].title()}"
            value = f"{invitation} [{account.get('account_name') or account['account_id']}]({link}) · {visibility} · {tracker} · {linked}"
            embed.add_field(name=name, value=value, inline=False)
        if len(accounts) > 25:
            embed.set_footer(text=f"Es gibt weitere {len(accounts) - 25} Einträge.")
        await interaction.followup.send(embed=embed, ephemeral=True)

    @streamalerts.command(name="status", description="Zeige deine eigenen Stream-Verknüpfungen")
    async def status_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        accounts = await asyncio.to_thread(
            StreamAccountManager.get_accounts_for_discord_user,
            str(interaction.guild_id), str(interaction.user.id),
        )
        if not accounts:
            await interaction.followup.send("Du hast auf diesem Server keine Stream-Verknüpfung.", ephemeral=True)
            return
        lines = []
        for account in accounts:
            live = "🔴 live" if account.get("is_live") else "⚫ offline"
            lines.append(
                f"• **{account['platform'].title()}** `{account['account_id']}` – "
                f"{account.get('invitation_status', 'none')} · {live}"
            )
        await interaction.followup.send("📺 **Deine Stream-Kanäle**\n" + "\n".join(lines), ephemeral=True)

    @streamalerts.command(name="check", description="Prüfe einen Stream-Kanal jetzt, ohne einen Alert auszulösen")
    @app_commands.describe(account_id="ID aus /streamalerts list")
    async def check_cmd(self, interaction: discord.Interaction, account_id: int) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        account = await self._account_for_guild(account_id, interaction.guild_id)
        if not account:
            await interaction.followup.send("Dieser Account wurde auf diesem Server nicht gefunden.", ephemeral=True)
            return
        status = await StreamDetector.check(
            account["platform"], account["account_id"], account.get("stream_url")
        )
        if status.error:
            await interaction.followup.send(f"❌ Prüfung fehlgeschlagen: {status.error}", ephemeral=True)
            return
        await interaction.followup.send(
            f"{'🔴 **LIVE**' if status.is_live else '⚫ **offline**'} · "
            f"{status.title or account.get('account_name') or account['account_id']}",
            ephemeral=True,
        )

    @streamalerts.command(name="resend", description="Sende eine Stream-Einladung erneut")
    @app_commands.describe(account_id="ID aus /streamalerts list")
    async def resend_cmd(self, interaction: discord.Interaction, account_id: int) -> None:
        if not await self._require_admin(interaction):
            return
        await interaction.response.defer(ephemeral=True)
        account = await self._account_for_guild(account_id, interaction.guild_id)
        if not account or not account.get("discord_user_id"):
            await interaction.followup.send("Dieser Account hat kein verknüpftes Server-Mitglied.", ephemeral=True)
            return
        member = interaction.guild.get_member(int(account["discord_user_id"]))
        if not member:
            await interaction.followup.send("Das verknüpfte Mitglied ist nicht mehr auf dem Server.", ephemeral=True)
            return
        token = await asyncio.to_thread(StreamAccountManager.issue_new_invitation_token, account_id)
        if not token:
            await interaction.followup.send("Es konnte keine neue Einladung erstellt werden.", ephemeral=True)
            return
        refreshed = await asyncio.to_thread(StreamAccountManager.get_account, account_id)
        self.bot.add_view(InvitationView(account_id, StreamAccountManager, self.bot))
        sent = await self._send_invitation(refreshed, member)
        await interaction.followup.send(
            "✅ Einladung per DM gesendet." if sent else "⚠️ Einladung erstellt, aber die DM ist blockiert.",
            ephemeral=True,
        )

    # Invitation and checker internals -------------------------------------
    async def _send_invitation(self, account: dict[str, Any], member: discord.Member) -> bool:
        try:
            channel = account.get("channel_id")
            destination = f"<#{channel}>" if channel else "dem konfigurierten Alert-Kanal"
            embed = discord.Embed(
                title="📺 Stream-Notifier: Einladung",
                description=(
                    f"Das Team von **{member.guild.name}** möchte deinen {account['platform'].title()}-Kanal "
                    f"**{account.get('account_name') or account['account_id']}** verknüpfen.\n\n"
                    f"Live-Alerts: **{'an' if account.get('alert_enabled') is not False else 'aus'}**\n"
                    f"Ziel: {destination}\n\n"
                    "Mit Annahme bestätigst du, dass du diesen Kanal verwaltest."
                ),
                color=discord.Color.blurple(),
            )
            embed.set_footer(text="Die Einladung ist sieben Tage gültig.")
            await member.send(embed=embed, view=InvitationView(account["id"], StreamAccountManager, self.bot))
            return True
        except discord.Forbidden:
            logger.info("[stream] DM an %s blockiert", member.id)
        except discord.HTTPException as exc:
            logger.warning("[stream] Einladung an %s fehlgeschlagen: %s", member.id, exc)
        return False

    async def _require_admin(self, interaction: discord.Interaction) -> bool:
        if interaction.guild and has_command_rights(interaction):
            return True
        await interaction.response.send_message("Dafür fehlen dir die Berechtigungen.", ephemeral=True)
        return False

    async def _account_for_guild(self, account_id: int, guild_id: Any) -> Optional[dict[str, Any]]:
        account = await asyncio.to_thread(StreamAccountManager.get_account, account_id)
        return account if account and str(account.get("guild_id")) == str(guild_id) else None

    @tasks.loop(seconds=CHECK_INTERVAL)
    async def _checker_task(self) -> None:
        accounts = await asyncio.to_thread(StreamAccountManager.get_active_accounts)
        semaphore = asyncio.Semaphore(self.CONCURRENT_CHECKS)

        async def guarded(account: dict[str, Any]) -> None:
            async with semaphore:
                await self._check_one_account(account)

        results = await asyncio.gather(*(guarded(account) for account in accounts), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.error("[stream] Unbehandelter Checker-Fehler: %s", result)
        # Also repairs changes interrupted by downtime and retries failed Discord edits.
        await reconcile_live_members(self.bot)

    @_checker_task.before_loop
    async def _before_checker(self) -> None:
        await self.bot.wait_until_ready()

    async def _check_one_account(self, account: dict[str, Any]) -> None:
        account_id = int(account["id"])
        if account_id in self._checking_account_ids:
            return
        self._checking_account_ids.add(account_id)
        try:
            status = await StreamDetector.check(
                account["platform"], account["account_id"], account.get("stream_url")
            )
            now = datetime.now(timezone.utc).isoformat()
            if status.error:
                await asyncio.to_thread(StreamAccountManager.update_account, account_id, {
                    "last_error": status.error,
                    "last_check_at": now,
                })
                return

            updates: dict[str, Any] = {"last_error": None, "last_check_at": now}
            if status.channel_name and status.channel_name != account.get("account_name"):
                updates["account_name"] = status.channel_name[:200]
            await asyncio.to_thread(StreamAccountManager.update_account, account_id, updates)
            if status.is_live and not account.get("is_live"):
                logger.info("[stream] live: %s/%s", account["platform"], account["account_id"])
                await handle_live_transition(self.bot, account, status)
            elif status.is_live and account.get("is_live"):
                await refresh_live_message(self.bot, account, status)
            elif not status.is_live and account.get("is_live"):
                logger.info("[stream] offline: %s/%s", account["platform"], account["account_id"])
                recording_url = await StreamDetector.find_recording(
                    account["platform"],
                    account["account_id"],
                    account.get("last_stream_url"),
                    account.get("last_stream_started_at") or account.get("live_since"),
                )
                await handle_offline_transition(self.bot, account, recording_url)
            elif not status.is_live:
                await self._maybe_attach_recording(account)
        except Exception:
            logger.exception("[stream] Prüfung für Account %s fehlgeschlagen", account_id)
        finally:
            self._checking_account_ids.discard(account_id)

    async def _maybe_attach_recording(self, account: dict[str, Any]) -> None:
        """Retry VOD discovery briefly: Twitch archives can take minutes to appear."""
        if account.get("recording_url") or not account.get("live_message_id"):
            return
        ended_at = self._parse_timestamp(account.get("stream_ended_at"))
        if not ended_at:
            return
        now = datetime.now(timezone.utc)
        if now - ended_at > self.RECORDING_RECHECK_WINDOW:
            return
        last_check = self._parse_timestamp(account.get("recording_checked_at"))
        if last_check and now - last_check < self.RECORDING_RECHECK_INTERVAL:
            return
        # Claim this retry before network I/O so a second checker cannot issue
        # the same VOD request if a future loop configuration overlaps.
        await asyncio.to_thread(StreamAccountManager.update_account, account["id"], {
            "recording_checked_at": now.isoformat(),
        })
        recording_url = await StreamDetector.find_recording(
            account["platform"],
            account["account_id"],
            account.get("last_stream_url"),
            account.get("last_stream_started_at"),
        )
        if recording_url:
            await attach_recording(self.bot, account, recording_url)

    @staticmethod
    def _parse_timestamp(value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(StreamAlertsCog(bot))
