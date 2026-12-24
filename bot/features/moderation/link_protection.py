"""
bot/features/moderation/link_protection.py
===========================================
Link Protection – Blockiert unerlaubte Links in Nachrichten.

BEREITSTELLUNG:
  1. Führe das SQL-Schema in Supabase aus (siehe unten).
  2. Lade das Cog in server.py: "bot.features.moderation.link_protection"
  3. Nutze /linkprotection setup, um das System zu konfigurieren.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Optional, Set, List, Dict, Any, Tuple
from urllib.parse import urlparse

import discord
from discord import app_commands
from discord.ext import commands

from bot.core.supabase_client import get_supabase
from bot.utils.logger import get_logger
from bot.utils.permissions import has_command_rights

logger = get_logger("link_protection")

# ── Reguläre Ausdrücke ──────────────────────────────────────────────────────
# Discord recognises bare domains as links as well.  Do the same here, while
# deliberately excluding e-mail addresses (the negative lookbehind for @).
# Final punctuation is removed by _normalise_url rather than by this pattern.
URL_PATTERN = re.compile(
    r"(?<![\w@.-])(?:https?://|www\.)[^\s<>\[\]{}\"']+"
    r"|(?<![\w@.-])(?:[^\W_](?:[^\W_]|-){0,61}[^\W_]|[^\W_])\."
    r"(?:(?:[^\W_](?:[^\W_]|-){0,61}[^\W_]|[^\W_])\.)*"
    r"(?:[a-z\u0080-\uffff]{2,63}|xn--[a-z0-9-]{2,59})(?::\d{1,5})?"
    r"(?:[/?#][^\s<>\[\]{}\"']*)?(?![\w-])",
    re.IGNORECASE,
)

YOUTUBE_CHANNEL_PATTERN = re.compile(
    r'(?:youtube\.com/(?:channel/|c/|user/|@))([a-zA-Z0-9_-]+)',
    re.IGNORECASE
)

TWITCH_CHANNEL_PATTERN = re.compile(
    r'(?:twitch\.tv/|clips\.twitch\.tv/)([a-zA-Z0-9_]+)',
    re.IGNORECASE
)


# ── Datenbank-Helfer ────────────────────────────────────────────────────────

def _get_link_config(server_id: str) -> dict:
    """Holt die Link-Protection-Konfiguration für einen Server."""
    try:
        sb = get_supabase()
        r = sb.table("link_protection_config") \
            .select("*") \
            .eq("server_id", server_id) \
            .execute()
        if r.data:
            return r.data[0]
    except Exception as e:
        logger.error(f"[link_protection] _get_link_config: {e}")
    return {}


def _set_link_config(server_id: str, data: dict):
    """Save configuration for the specified guild."""
    get_supabase().table("link_protection_config").upsert(
        {**data, "server_id": server_id}, on_conflict="server_id"
    ).execute()


def _get_allowed_links(server_id: str) -> List[dict]:
    """Holt alle erlaubten Links/Domains für einen Server."""
    try:
        sb = get_supabase()
        r = sb.table("link_protection_allowed") \
            .select("*") \
            .eq("server_id", server_id) \
            .execute()
        return r.data or []
    except Exception as e:
        logger.error(f"[link_protection] _get_allowed_links: {e}")
        return []


def _add_allowed_link(server_id: str, url: str, created_by: str, channel_id: Optional[str] = None, user_id: Optional[str] = None) -> bool:
    """Fügt eine erlaubte Domain/URL hinzu."""
    try:
        sb = get_supabase()
        host, path = _normalise_url(url)
        if not host:
            return False
        # Store one canonical value so adding and removing a domain work with
        # or without a scheme and trailing slash.
        base_url = f"{host}{path}"

        sb.table("link_protection_allowed").insert({
            "server_id": server_id,
            "url": base_url,
            "channel_id": channel_id,
            "user_id": user_id,
            "created_by": created_by,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }).execute()
        return True
    except Exception as e:
        logger.error(f"[link_protection] _add_allowed_link: {e}")
        return False


def _delete_allowed_link(server_id: str, url: str):
    try:
        sb = get_supabase()
        host, path = _normalise_url(url)
        if not host:
            return
        # Older installations may contain the same value with http(s)://.
        # Remove all equivalent forms so a whitelist entry cannot become
        # impossible to manage after the canonicalisation update.
        for value in {url.strip().rstrip("/"), f"{host}{path}", f"https://{host}{path}", f"http://{host}{path}"}:
            sb.table("link_protection_allowed") \
                .delete().eq("server_id", server_id).eq("url", value).execute()
    except Exception as e:
        logger.error(f"[link_protection] _delete_allowed_link: {e}")


def _get_whitelisted_channels(server_id: str, platform: str) -> Set[str]:
    """Holt alle whitelisteten YouTube-/Twitch-Kanäle."""
    try:
        sb = get_supabase()
        r = sb.table("link_protection_platform_whitelist") \
            .select("channel_id") \
            .eq("server_id", server_id) \
            .eq("platform", platform) \
            .execute()
        return {_normalise_platform_channel(platform, row["channel_id"]) for row in (r.data or [])}
    except Exception as e:
        logger.error(f"[link_protection] _get_whitelisted_channels: {e}")
        return set()


def _add_whitelisted_channel(server_id: str, platform: str, channel_id: str):
    try:
        sb = get_supabase()
        sb.table("link_protection_platform_whitelist").insert({
            "server_id": server_id,
            "platform": platform,
            "channel_id": _normalise_platform_channel(platform, channel_id),
        }).execute()
    except Exception as e:
        logger.error(f"[link_protection] _add_whitelisted_channel: {e}")


def _remove_whitelisted_channel(server_id: str, platform: str, channel_id: str):
    try:
        sb = get_supabase()
        sb.table("link_protection_platform_whitelist") \
            .delete() \
            .eq("server_id", server_id) \
            .eq("platform", platform) \
            .eq("channel_id", _normalise_platform_channel(platform, channel_id)) \
            .execute()
    except Exception as e:
        logger.error(f"[link_protection] _remove_whitelisted_channel: {e}")


def _is_user_allowed(server_id: str, user_id: str) -> bool:
    """True only for an explicit, active (or permanent) user exemption."""
    try:
        sb = get_supabase()
        r = sb.table("link_protection_user_allow") \
            .select("allowed_until") \
            .eq("server_id", server_id) \
            .eq("user_id", user_id) \
            .execute()
        if not r.data:
            return False
        allowed_until = r.data[0].get("allowed_until")
        # NULL is the documented value for a permanent exemption.  It must
        # not be confused with a missing row, which means "not allowed".
        if allowed_until is None:
            return True
        expires = datetime.fromisoformat(allowed_until.replace("Z", "+00:00"))
        return expires > datetime.now(timezone.utc)
    except Exception as e:
        logger.error(f"[link_protection] _is_user_allowed: {e}")
    return False


def _set_user_allowed_until(server_id: str, user_id: str, allowed_until: Optional[datetime]):
    try:
        sb = get_supabase()
        existing = sb.table("link_protection_user_allow") \
            .select("server_id") \
            .eq("server_id", server_id) \
            .eq("user_id", user_id) \
            .execute()
        data = {
            "server_id": server_id,
            "user_id": user_id,
            "allowed_until": allowed_until.isoformat() if allowed_until else None,
        }
        if existing.data:
            sb.table("link_protection_user_allow").update(data) \
                .eq("server_id", server_id).eq("user_id", user_id).execute()
        else:
            sb.table("link_protection_user_allow").insert(data).execute()
    except Exception as e:
        logger.error(f"[link_protection] _set_user_allowed_until: {e}")
        raise


def _remove_user_allow(server_id: str, user_id: str):
    try:
        get_supabase().table("link_protection_user_allow") \
            .delete().eq("server_id", server_id).eq("user_id", user_id).execute()
    except Exception as e:
        logger.error(f"[link_protection] _remove_user_allow: {e}")


def _get_allowed_roles(server_id: str) -> Set[str]:
    """Return role IDs with a permanent link exemption in this server."""
    try:
        rows = (get_supabase().table("link_protection_role_allow")
                .select("role_id").eq("server_id", server_id).execute().data or [])
        return {str(row["role_id"]) for row in rows if row.get("role_id")}
    except Exception as e:
        logger.error("[link_protection] _get_allowed_roles: %s", e)
        return set()


def _allow_role(server_id: str, role_id: str):
    try:
        get_supabase().table("link_protection_role_allow").upsert(
            {"server_id": server_id, "role_id": str(role_id)},
            on_conflict="server_id,role_id",
        ).execute()
    except Exception as e:
        logger.error("[link_protection] _allow_role: %s", e)


def _remove_allowed_role(server_id: str, role_id: str):
    try:
        get_supabase().table("link_protection_role_allow").delete().eq(
            "server_id", server_id
        ).eq("role_id", str(role_id)).execute()
    except Exception as e:
        logger.error("[link_protection] _remove_allowed_role: %s", e)


def _log_action(server_id: str, action: str, user_id: str, target_url: str, moderator_id: Optional[str] = None):
    """Loggt eine Link-Protection-Aktion."""
    try:
        sb = get_supabase()
        sb.table("link_protection_logs").insert({
            "server_id": server_id,
            "action": action,
            "user_id": user_id,
            "target_url": target_url,
            "moderator_id": moderator_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }).execute()
    except Exception as e:
        logger.error(f"[link_protection] _log_action: {e}")


# ── Helper-Funktionen ──────────────────────────────────────────────────────

def _strip_url_punctuation(value: str) -> str:
    """Strip prose punctuation without damaging balanced URL parentheses."""
    value = value.strip()
    while value and value[-1] in ".,!?;:\"'}]":
        value = value[:-1]
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    return value


def _normalise_url(value: str) -> Tuple[str, str]:
    """Return a validated, canonical host/path pair, or ('', '') if invalid."""
    value = _strip_url_punctuation(str(value or ""))
    if not value or any(char.isspace() for char in value):
        return "", ""
    try:
        # Reject schemes without // and credentials in URLs.
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value) and not re.match(r"^https?://", value, re.I):
            return "", ""
        parsed = urlparse(value if "://" in value else f"//{value}")
        if parsed.scheme and parsed.scheme.lower() not in {"http", "https"}:
            return "", ""
        if parsed.username is not None or parsed.password is not None:
            return "", ""
        host = (parsed.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        # Accessing .port validates malformed and out-of-range port values.
        port = parsed.port
        if port is not None and port != (443 if parsed.scheme.lower() == "https" else 80):
            return "", ""
    except (UnicodeError, ValueError):
        return "", ""
    if not host or len(host) > 253 or any(not label or len(label) > 63 for label in host.split(".")):
        return "", ""
    if not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) for label in host.split(".")):
        return "", ""
    # Do not let an allowed path prefix cover traversal outside that prefix.
    from urllib.parse import unquote
    decoded_path = unquote(parsed.path)
    if "\\" in decoded_path or any(part in {".", ".."} for part in decoded_path.split("/")):
        return "", ""
    path = parsed.path.rstrip("/")
    return host, path


def _is_allowed_url(url: str, allowed_links: List[dict], channel_id: str, user_id: str) -> bool:
    """Match only an exact domain/subdomain and an optional path prefix."""
    host, path = _normalise_url(url)
    if not host:
        return False
    for entry in allowed_links:
        if entry.get("channel_id") and str(entry["channel_id"]) != channel_id:
            continue
        if entry.get("user_id") and str(entry["user_id"]) != user_id:
            continue
        entry_host, entry_path = _normalise_url(entry.get("url", ""))
        if not entry_host:
            continue
        domain_match = host == entry_host or host.endswith(f".{entry_host}")
        path_match = not entry_path or path == entry_path or path.startswith(f"{entry_path}/")
        if domain_match and path_match:
            return True
    return False


def _exact_url(value: str) -> str:
    """Canonical web URL including query and fragment for single-link grants."""
    from urllib.parse import urlsplit, urlunsplit
    value = _strip_url_punctuation(value)
    host, _ = _normalise_url(value)
    if not host:
        return ""
    parsed = urlsplit(value if "://" in value else "https://" + value)
    return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/", parsed.query, parsed.fragment))


def _get_exact_links(server_id: str, user_id: str) -> set[str]:
    rows = (get_supabase().table("link_protection_exact_allow").select("url")
            .eq("server_id", server_id).in_("user_id", ["", user_id]).execute().data or [])
    return {row["url"] for row in rows}


def _allow_exact_link(server_id: str, user_id: str, url: str, moderator_id: str, client=None):
    canonical = _exact_url(url)
    if not canonical:
        raise ValueError("Ungültiger Link")
    (client or get_supabase()).table("link_protection_exact_allow").upsert(
        {"server_id": server_id, "user_id": user_id, "url": canonical, "created_by": moderator_id},
        on_conflict="server_id,user_id,url",
    ).execute()


def _platform_parts(url: str) -> tuple[str, list[str]]:
    host, path = _normalise_url(url)
    return host, [part for part in path.split("/") if part]


def _extract_youtube_channel(url: str) -> Optional[str]:
    """Accept only explicit channel URLs on a genuine YouTube host."""
    host, parts = _platform_parts(url)
    if host not in {"youtube.com", "www.youtube.com", "m.youtube.com"} or not parts:
        return None
    if parts[0].startswith("@"):
        channel = parts[0][1:]
    elif parts[0].lower() in {"channel", "c", "user"} and len(parts) >= 2:
        channel = parts[1]
    else:
        return None
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", channel):
        return None
    return _normalise_platform_channel("youtube", channel)


def _extract_twitch_channel(url: str) -> Optional[str]:
    """Accept channel pages and explicit video listings, never clip IDs."""
    host, parts = _platform_parts(url)
    if host not in {"twitch.tv", "www.twitch.tv", "m.twitch.tv"} or not parts:
        return None
    if parts[0].lower() in {"directory", "videos", "downloads", "settings", "search", "subscriptions", "inventory", "p"}:
        return None
    if len(parts) > 1 and parts[1].lower() not in {"videos", "clips", "about", "schedule"}:
        return None
    if len(parts) > 2:
        return None
    channel = parts[0]
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,25}", channel):
        return None
    return _normalise_platform_channel("twitch", channel)


def _normalise_platform_channel(platform: str, channel_id: str) -> str:
    value = str(channel_id or "").strip().lstrip("@").rstrip("/")
    # YouTube channel IDs are case-sensitive; handles are not.
    if platform == "youtube" and value.startswith("UC"):
        return value
    return value.lower()


# ── Views für den Link-Approval-Workflow ───────────────────────────────────

class LinkApprovalView(discord.ui.View):
    """Moderator actions for one blocked URL."""
    def __init__(self, server_id: str, user_id: str, url: str, original_message: discord.Message):
        super().__init__(timeout=300)
        self.server_id = server_id
        self.user_id = user_id
        self.url = url
        self.original_message = original_message
        self.completed = False
        self._lock = asyncio.Lock()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if (not interaction.guild or str(interaction.guild_id) != self.server_id
                or not has_command_rights(interaction, "discord.linkprotection.approve")):
            await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Diesen Link für Mitglied", style=discord.ButtonStyle.success)
    async def allow_exact(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "allow_exact", self.user_id)

    @discord.ui.button(label="Diesen Link für alle", style=discord.ButtonStyle.secondary)
    async def allow_for_all(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "allow_exact", "")

    @discord.ui.button(label="Mitglied zeitweise", style=discord.ButtonStyle.primary)
    async def temp_allow_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TempAllowModal(self, interaction.message))

    @discord.ui.button(label="Mitglied dauerhaft", style=discord.ButtonStyle.secondary)
    async def permanent_allow_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "allow_user")

    @discord.ui.button(label="Ablehnen", style=discord.ButtonStyle.danger)
    async def deny(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._apply(interaction, "deny")

    async def _apply(self, interaction, action, scope=None, until=None, approval_message=None):
        if (str(interaction.guild_id) != self.server_id
                or not has_command_rights(interaction, "discord.linkprotection.approve")):
            await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
            return
        async with self._lock:
            if self.completed:
                await interaction.response.send_message("Diese Anfrage wurde bereits bearbeitet.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True)
            try:
                if action == "allow_exact":
                    await asyncio.to_thread(_allow_exact_link, self.server_id, scope, self.url, str(interaction.user.id))
                elif action == "allow_user":
                    await asyncio.to_thread(_set_user_allowed_until, self.server_id, self.user_id, until)
                await asyncio.to_thread(_log_action, self.server_id, action, self.user_id, self.url, str(interaction.user.id))
            except Exception:
                logger.exception("[link_protection] Freigabe konnte nicht gespeichert werden")
                await interaction.followup.send("Freigabe konnte nicht gespeichert werden. Datenbank prüfen.", ephemeral=True)
                return
            self.completed = True
            for child in self.children:
                child.disabled = True
            message = approval_message or interaction.message
            if message:
                try:
                    await message.edit(view=self)
                except discord.HTTPException:
                    logger.warning("[link_protection] Freigabeansicht konnte nicht aktualisiert werden")
            self.stop()
            await interaction.followup.send("Anfrage bearbeitet.", ephemeral=True)


class TempAllowModal(discord.ui.Modal, title="Temporäre Freigabe"):
    duration = discord.ui.TextInput(label="Dauer in Minuten", placeholder="z. B. 30", max_length=4)

    def __init__(self, parent_view, message):
        super().__init__()
        self.parent_view = parent_view
        self.message = message

    async def on_submit(self, interaction: discord.Interaction):
        if (not interaction.guild or str(interaction.guild_id) != self.parent_view.server_id
                or not has_command_rights(interaction, "discord.linkprotection.approve")):
            await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
            return
        try:
            minutes = int(self.duration.value)
            if not 1 <= minutes <= 1440:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("Bitte 1 bis 1440 Minuten eingeben.", ephemeral=True)
            return
        await self.parent_view._apply(interaction, "allow_user", until=datetime.now(timezone.utc) + timedelta(minutes=minutes), approval_message=self.message)


# ── Cog ────────────────────────────────────────────────────────────────────

class LinkProtectionCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self._allowed_cache: Dict[str, List[dict]] = {}
        self._config_cache: Dict[str, dict] = {}

    linkprotection = app_commands.Group(
        name="linkprotection",
        description="Link-Protection System",
    )

    # ── Setup ───────────────────────────────────────────────────────────────

    @linkprotection.command(name="setup", description="[Admin] Konfiguriere die Link-Protection")
    async def linkprotection_setup(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        config = _get_link_config(str(interaction.guild_id))
        view = LinkProtectionSetupView(interaction.guild_id, config)
        await interaction.response.send_message(embed=view.build_embed(), view=view, ephemeral=True)

    # ── Whitelist verwalten ────────────────────────────────────────────────

    @linkprotection.command(name="whitelist_add", description="[Admin] Füge eine URL/Domain zur Whitelist hinzu")
    @app_commands.describe(url="Die URL oder Domain (z.B. https://example.com)")
    async def whitelist_add(self, interaction: discord.Interaction, url: str):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        if not _add_allowed_link(str(interaction.guild_id), url, str(interaction.user.id)):
            await interaction.response.send_message("❌ Ungültige URL/Domain oder der Eintrag existiert bereits.", ephemeral=True)
            return
        self._allowed_cache.pop(str(interaction.guild_id), None)
        await interaction.response.send_message(f"✅ `{url}` wurde zur Whitelist hinzugefügt.", ephemeral=True)

    @linkprotection.command(name="whitelist_remove", description="[Admin] Entferne eine URL/Domain von der Whitelist")
    @app_commands.describe(url="Die URL oder Domain")
    async def whitelist_remove(self, interaction: discord.Interaction, url: str):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        host, path = _normalise_url(url)
        domain = f"{host}{path}" if host else url
        _delete_allowed_link(str(interaction.guild_id), url)
        self._allowed_cache.pop(str(interaction.guild_id), None)
        await interaction.response.send_message(f"✅ `{domain}` wurde von der Whitelist entfernt.", ephemeral=True)

    @linkprotection.command(name="whitelist_list", description="Zeige alle whitelisteten URLs/Domains")
    async def whitelist_list(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        allowed = _get_allowed_links(str(interaction.guild_id))
        if not allowed:
            await interaction.response.send_message("📭 Keine Einträge auf der Whitelist.", ephemeral=True)
            return

        embed = discord.Embed(
            title="🌐 Whitelist (URLs/Domains)",
            color=discord.Color.blurple(),
            timestamp=datetime.now(timezone.utc)
        )
        for entry in allowed:
            embed.add_field(
                name=entry["url"],
                value=f"Freigegeben von <@{entry['created_by']}>",
                inline=False
            )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── YouTube/Twitch Channel Whitelist ──────────────────────────────────

    @linkprotection.command(name="channel_add", description="[Admin] Füge einen YouTube/Twitch-Kanal zur Whitelist hinzu")
    @app_commands.describe(
        platform="youtube oder twitch",
        channel_id="Kanal-ID oder Handle (z.B. @name oder UCxxxxx)"
    )
    @app_commands.choices(platform=[
        app_commands.Choice(name="YouTube", value="youtube"),
        app_commands.Choice(name="Twitch", value="twitch"),
    ])
    async def channel_add(self, interaction: discord.Interaction, platform: str, channel_id: str):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        _add_whitelisted_channel(str(interaction.guild_id), platform, channel_id.strip())
        await interaction.response.send_message(
            f"✅ Kanal `{channel_id}` ({platform}) wurde zur Whitelist hinzugefügt.",
            ephemeral=True
        )

    @linkprotection.command(name="channel_remove", description="[Admin] Entferne einen YouTube/Twitch-Kanal von der Whitelist")
    @app_commands.describe(
        platform="youtube oder twitch",
        channel_id="Kanal-ID oder Handle"
    )
    @app_commands.choices(platform=[
        app_commands.Choice(name="YouTube", value="youtube"),
        app_commands.Choice(name="Twitch", value="twitch"),
    ])
    async def channel_remove(self, interaction: discord.Interaction, platform: str, channel_id: str):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        _remove_whitelisted_channel(str(interaction.guild_id), platform, channel_id.strip())
        await interaction.response.send_message(
            f"✅ Kanal `{channel_id}` ({platform}) wurde von der Whitelist entfernt.",
            ephemeral=True
        )

    @linkprotection.command(name="channel_list", description="[Admin] Zeige alle whitelisteten YouTube/Twitch-Kanäle")
    async def channel_list(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        yt = _get_whitelisted_channels(str(interaction.guild_id), "youtube")
        tw = _get_whitelisted_channels(str(interaction.guild_id), "twitch")

        embed = discord.Embed(
            title="📺 Whitelist (YouTube/Twitch-Kanäle)",
            color=discord.Color.blurple(),
            timestamp=datetime.now(timezone.utc)
        )
        if yt:
            embed.add_field(name="YouTube", value="\n".join(f"`{c}`" for c in yt) or "Keine", inline=True)
        if tw:
            embed.add_field(name="Twitch", value="\n".join(f"`{c}`" for c in tw) or "Keine", inline=True)
        if not yt and not tw:
            embed.description = "Keine Kanäle whitelistet."

        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ── User-Freigabe verwalten ────────────────────────────────────────────

    @linkprotection.command(name="user_allow", description="[Admin] Schalte einen User dauerhaft für Links frei")
    @app_commands.describe(user="Der User")
    async def user_allow(self, interaction: discord.Interaction, user: discord.Member):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        _set_user_allowed_until(str(interaction.guild_id), str(user.id), None)
        await interaction.response.send_message(
            f"✅ {user.mention} kann jetzt dauerhaft Links senden.",
            ephemeral=True
        )

    @linkprotection.command(name="user_remove", description="[Admin] Entferne die Link-Freigabe eines Users")
    @app_commands.describe(user="Der User")
    async def user_remove(self, interaction: discord.Interaction, user: discord.Member):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        _remove_user_allow(str(interaction.guild_id), str(user.id))
        await interaction.response.send_message(
            f"✅ {user.mention} kann jetzt keine Links mehr senden.",
            ephemeral=True
        )

    @linkprotection.command(name="role_allow", description="[Admin] Erlaube einer Rolle dauerhaft Links zu senden")
    @app_commands.describe(role="Rolle, deren Mitglieder Links senden dürfen")
    async def role_allow(self, interaction: discord.Interaction, role: discord.Role):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        _allow_role(str(interaction.guild_id), str(role.id))
        await interaction.response.send_message(
            f"✅ Mitglieder mit {role.mention} dürfen dauerhaft Links senden.", ephemeral=True
        )

    @linkprotection.command(name="role_remove", description="[Admin] Entferne die dauerhafte Link-Freigabe einer Rolle")
    @app_commands.describe(role="Rolle, deren Link-Freigabe entfernt wird")
    async def role_remove(self, interaction: discord.Interaction, role: discord.Role):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        _remove_allowed_role(str(interaction.guild_id), str(role.id))
        await interaction.response.send_message(
            f"✅ Die Link-Freigabe für {role.mention} wurde entfernt.", ephemeral=True
        )

    @linkprotection.command(name="role_list", description="Zeige dauerhaft freigeschaltete Rollen")
    async def role_list(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        role_ids = await asyncio.to_thread(_get_allowed_roles, str(interaction.guild_id))
        mentions = [f"<@&{role_id}>" for role_id in sorted(role_ids)]
        embed = discord.Embed(
            title="👥 Dauerhaft freigeschaltete Rollen",
            description="\n".join(mentions) if mentions else "Keine Rollen freigeschaltet.",
            color=discord.Color.blurple(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @linkprotection.command(name="user_list", description="Zeige alle temporär freigeschalteten User")
    async def user_list(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        try:
            sb = get_supabase()
            r = sb.table("link_protection_user_allow") \
                .select("*") \
                .eq("server_id", str(interaction.guild_id)) \
                .execute()
            users = r.data or []
            now = datetime.now(timezone.utc)
            embed = discord.Embed(
                title="👤 Freigeschaltete User",
                color=discord.Color.blurple(),
                timestamp=now
            )

            for entry in users:
                uid = entry["user_id"]
                until = entry.get("allowed_until")
                if until:
                    dt = datetime.fromisoformat(until.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt > now:
                        status = f"bis <t:{int(dt.timestamp())}:R>"
                    else:
                        status = "⚠️ Abgelaufen"
                else:
                    status = "♾️ Dauerhaft"

                embed.add_field(
                    name=f"<@{uid}>",
                    value=status,
                    inline=True
                )

            if not users:
                embed.description = "Keine User freigeschaltet."

            await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"❌ Fehler: {e}", ephemeral=True)

    # ── On-Message-Listener ────────────────────────────────────────────────

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return

        # Most messages contain no links. Avoid any database requests for them.
        urls = URL_PATTERN.findall(message.content)
        if not urls:
            return
        if message.author.guild_permissions.administrator:
            return

        server_id = str(message.guild.id)
        # The Supabase client is synchronous.  Keep slow database I/O off the
        # Discord event loop so a temporary database slowdown does not stall
        # the entire bot.
        config = await asyncio.to_thread(_get_link_config, server_id)
        if not config.get("enabled", False):
            return

        allowed_channels = config.get("allowed_channel_ids", "")
        if allowed_channels:
            allowed_ids = [cid.strip() for cid in allowed_channels.split(",") if cid.strip()]
            if str(message.channel.id) in allowed_ids:
                return

        try:
            exact_links = await asyncio.to_thread(_get_exact_links, server_id, str(message.author.id))
        except Exception:
            logger.exception("[link_protection] Einzel-Link-Freigaben nicht verfügbar")
            exact_links = set()

        allowed_links, whitelisted_yt, whitelisted_tw, user_is_allowed, allowed_role_ids = await asyncio.gather(
            asyncio.to_thread(_get_allowed_links, server_id),
            asyncio.to_thread(_get_whitelisted_channels, server_id, "youtube"),
            asyncio.to_thread(_get_whitelisted_channels, server_id, "twitch"),
            asyncio.to_thread(_is_user_allowed, server_id, str(message.author.id)),
            asyncio.to_thread(_get_allowed_roles, server_id),
        )
        role_is_allowed = any(str(role.id) in allowed_role_ids for role in getattr(message.author, "roles", ()))

        blocked_url = None
        for url in urls:
            if _exact_url(url) in exact_links:
                continue
            if _is_allowed_url(url, allowed_links, str(message.channel.id), str(message.author.id)):
                continue

            yt_channel = _extract_youtube_channel(url)
            if yt_channel and yt_channel in whitelisted_yt:
                continue

            tw_channel = _extract_twitch_channel(url)
            if tw_channel and tw_channel in whitelisted_tw:
                continue

            if user_is_allowed or role_is_allowed:
                continue

            blocked_url = url
            break

        if blocked_url:
            try:
                await message.delete()
            except discord.Forbidden:
                logger.warning(f"[link_protection] Kann Nachricht nicht löschen in {message.channel.name}")
                return
            except discord.HTTPException as e:
                logger.error(f"[link_protection] Fehler beim Löschen: {e}")
                return

            embed = discord.Embed(
                title="🔒 Link blockiert",
                description=(
                    "Deine Nachricht enthielt einen Link, der nicht erlaubt ist.\n\n"
                    "**Mögliche Gründe:**\n"
                    "• Die Domain ist nicht auf der Whitelist\n"
                    "• Der YouTube/Twitch-Kanal ist nicht freigegeben\n"
                    "• Du hast keine Freigabe zum Senden von Links\n\n"
                    "Du kannst einen Moderator um Freigabe bitten."
                ),
                color=discord.Color.red(),
                timestamp=datetime.now(timezone.utc)
            )
            await asyncio.to_thread(_log_action, server_id, "block", str(message.author.id), blocked_url)
            view = LinkBlockedView(str(message.guild.id), str(message.author.id), blocked_url, message)
            try:
                await message.author.send(embed=embed, view=view)
            except (discord.Forbidden, discord.HTTPException):
                # DMs are optional; a disabled DM must not prevent audit logs.
                logger.info(f"[link_protection] DM an {message.author.id} nicht möglich")

            log_channel_id = config.get("moderation_log_channel_id")
            if log_channel_id:
                try:
                    log_channel = message.guild.get_channel(int(log_channel_id))
                except (TypeError, ValueError):
                    logger.warning("[link_protection] Ungültige Log-Kanal-ID für Server %s", server_id)
                    log_channel = None
                if log_channel:
                    log_embed = discord.Embed(
                        title="🔒 Link blockiert",
                        description=f"User: {message.author.mention}\nLink: {blocked_url}",
                        color=discord.Color.red(),
                        timestamp=datetime.now(timezone.utc)
                    )
                    log_embed.set_footer(text=f"User-ID: {message.author.id}")
                    try:
                        await log_channel.send(embed=log_embed, view=LinkApprovalView(server_id, str(message.author.id), blocked_url, message))
                    except (discord.Forbidden, discord.HTTPException) as e:
                        logger.warning("[link_protection] Moderationslog konnte nicht gesendet werden: %s", e)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        # Raw events also cover messages absent from Discord's message cache.
        if not payload.guild_id or "content" not in payload.data:
            return
        if payload.cached_message and payload.cached_message.content == payload.data["content"]:
            return
        channel = self.bot.get_channel(payload.channel_id)
        if channel is None:
            return
        try:
            message = await channel.fetch_message(payload.message_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return
        await self.on_message(message)


# ── View: Link blockiert (DM) ─────────────────────────────────────────────

class LinkBlockedView(discord.ui.View):
    def __init__(self, server_id: str, user_id: str, url: str, original_message: discord.Message):
        super().__init__(timeout=300)
        self.server_id = server_id
        self.user_id = user_id
        self.url = url
        self.original_message = original_message

    @discord.ui.button(label="🔗 Link freigeben lassen", style=discord.ButtonStyle.primary)
    async def request_approval(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != int(self.user_id):
            await interaction.response.send_message("❌ Diese Freigabeanfrage gehört nicht dir.", ephemeral=True)
            return
        config = _get_link_config(self.server_id)
        log_channel_id = config.get("moderation_log_channel_id")
        if not log_channel_id:
            await interaction.response.send_message("❌ Kein Moderation-Channel konfiguriert.", ephemeral=True)
            return

        # This button is shown in a DM, so interaction.guild is always None.
        guild = self.original_message.guild
        try:
            log_channel = guild.get_channel(int(log_channel_id)) if guild else None
        except (TypeError, ValueError):
            log_channel = None
        if not log_channel:
            await interaction.response.send_message("❌ Moderation-Channel nicht gefunden.", ephemeral=True)
            return

        embed = discord.Embed(
            title="🔗 Link-Freigabe angefragt",
            description=f"User: {interaction.user.mention}\nLink: {self.url}",
            color=discord.Color.orange(),
            timestamp=datetime.now(timezone.utc)
        )
        try:
            await log_channel.send(embed=embed, view=LinkApprovalView(self.server_id, self.user_id, self.url, self.original_message))
        except (discord.Forbidden, discord.HTTPException):
            await interaction.response.send_message("❌ Freigabe konnte nicht an die Moderation gesendet werden.", ephemeral=True)
            return
        button.disabled = True
        await interaction.response.edit_message(view=self)
        await interaction.followup.send("✅ Freigabe wurde angefragt.", ephemeral=True)


# ── Setup View ─────────────────────────────────────────────────────────────

class LinkProtectionSetupView(discord.ui.View):
    def __init__(self, guild_id: int, current_config: dict):
        super().__init__(timeout=300)
        self.guild_id = str(guild_id)
        self.config = current_config or {}
        self._rebuild()

    def build_embed(self) -> discord.Embed:
        enabled = self.config.get("enabled", False)
        log_channel = self.config.get("moderation_log_channel_id")
        allowed_channels = self.config.get("allowed_channel_ids", "")

        embed = discord.Embed(
            title="🔗 Linkschutz einrichten",
            color=discord.Color.green() if enabled else discord.Color.light_gray(),
            timestamp=datetime.now(timezone.utc)
        )
        embed.add_field(name="Status", value="✅ Aktiviert" if enabled else "❌ Deaktiviert", inline=True)
        embed.add_field(
            name="📋 Log-Kanal",
            value=f"<#{log_channel}>" if log_channel else "*Nicht gesetzt*",
            inline=True
        )
        embed.add_field(
            name="📢 Erlaubte Kanäle",
            value="\n".join(f"<#{cid.strip()}>" for cid in allowed_channels.split(",") if cid.strip()) or "*Keine*",
            inline=False
        )
        embed.set_footer(text="Wähle die Kanäle und klicke Speichern.")
        return embed

    def _rebuild(self):
        self.clear_items()

        log_sel = discord.ui.ChannelSelect(
            placeholder="📋 Moderation-Log-Kanal (Pflicht)",
            min_values=1, max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0
        )
        log_sel.callback = self._on_log_channel
        self.add_item(log_sel)

        allowed_sel = discord.ui.ChannelSelect(
            placeholder="📢 Kanäle ohne Prüfung (optional)",
            min_values=0, max_values=5,
            channel_types=[discord.ChannelType.text],
            row=1
        )
        allowed_sel.callback = self._on_allowed_channels
        self.add_item(allowed_sel)

        toggle_btn = discord.ui.Button(
            label="🔄 Aktivieren" if not self.config.get("enabled", False) else "🔄 Deaktivieren",
            style=discord.ButtonStyle.success if not self.config.get("enabled", False) else discord.ButtonStyle.danger,
            row=2
        )
        toggle_btn.callback = self._on_toggle
        self.add_item(toggle_btn)

        save_btn = discord.ui.Button(
            label="💾 Speichern",
            style=discord.ButtonStyle.primary,
            row=2
        )
        save_btn.callback = self._on_save
        self.add_item(save_btn)

    async def _on_log_channel(self, interaction: discord.Interaction):
        self.config["moderation_log_channel_id"] = interaction.data["values"][0]
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_allowed_channels(self, interaction: discord.Interaction):
        self.config["allowed_channel_ids"] = ",".join(interaction.data["values"])
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_toggle(self, interaction: discord.Interaction):
        self.config["enabled"] = not self.config.get("enabled", False)
        self._rebuild()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_save(self, interaction: discord.Interaction):
        if not self.config.get("moderation_log_channel_id"):
            await interaction.response.send_message(
                "❌ Bitte einen Log-Kanal auswählen.",
                ephemeral=True
            )
            return

        _set_link_config(self.guild_id, {
            "enabled": self.config.get("enabled", False),
            "moderation_log_channel_id": self.config.get("moderation_log_channel_id"),
            "allowed_channel_ids": self.config.get("allowed_channel_ids", ""),
        })

        embed = self.build_embed()
        embed.title = "✅ Link-Protection gespeichert!"
        embed.color = discord.Color.green()
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(embed=embed, view=self)


# ── SQL für die benötigten Tabellen ────────────────────────────────────────

SQL_SCHEMA = """
-- Tabelle für die Link-Protection-Konfiguration
CREATE TABLE IF NOT EXISTS link_protection_config (
    server_id TEXT PRIMARY KEY,
    enabled BOOLEAN DEFAULT FALSE,
    moderation_log_channel_id TEXT,
    allowed_channel_ids TEXT DEFAULT '',
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- Tabelle für erlaubte URLs/Domains (globale Whitelist)
CREATE TABLE IF NOT EXISTS link_protection_allowed (
    id BIGSERIAL PRIMARY KEY,
    server_id TEXT NOT NULL,
    url TEXT NOT NULL,
    channel_id TEXT,
    user_id TEXT,
    created_by TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (server_id, url)
);

-- Tabelle für YouTube/Twitch-Kanal-Whitelist
CREATE TABLE IF NOT EXISTS link_protection_platform_whitelist (
    id BIGSERIAL PRIMARY KEY,
    server_id TEXT NOT NULL,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'twitch')),
    channel_id TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (server_id, platform, channel_id)
);

-- Tabelle für User-Freigaben
CREATE TABLE IF NOT EXISTS link_protection_user_allow (
    server_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    allowed_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (server_id, user_id)
);

-- Dauerhafte Link-Freigaben für alle Mitglieder einer Rolle
CREATE TABLE IF NOT EXISTS link_protection_role_allow (
    server_id TEXT NOT NULL,
    role_id TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    PRIMARY KEY (server_id, role_id)
);
ALTER TABLE public.link_protection_role_allow ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE public.link_protection_role_allow FROM anon, authenticated;
GRANT ALL ON TABLE public.link_protection_role_allow TO service_role;

-- Tabelle für Logs
CREATE TABLE IF NOT EXISTS link_protection_logs (
    id BIGSERIAL PRIMARY KEY,
    server_id TEXT NOT NULL,
    action TEXT NOT NULL,
    user_id TEXT NOT NULL,
    target_url TEXT,
    moderator_id TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
"""


async def setup(bot: commands.Bot):

    await bot.add_cog(LinkProtectionCog(bot))
