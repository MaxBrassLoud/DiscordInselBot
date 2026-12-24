"""Shared, additive permissions for a single Discord guild.

Only registered permissions can be stored. Administration of this registry is
always reserved for Discord administrators and MBL.
"""
from __future__ import annotations

import logging
import threading
import time

from bot.core.setup_catalog import SETUP_GROUPS

log = logging.getLogger(__name__)

# Only actual Discord administrators and MBL may change this permission system.
ADMIN_ONLY_SETUP = frozenset({"role-permissions"})
ALL_BOT_PERMISSIONS = "bot.all"
DENY_PREFIX = "deny:"
SETUP_FEATURES = {
    feature.key: feature.name
    for group in SETUP_GROUPS.values() for feature in group if feature.web
}
SETUP_FEATURES["editable-messages"] = "Bearbeitbare Nachrichten"

# Explicitly listed commands only. Unknown commands never inherit permissions.
DISCORD_COMMANDS = {
    "bewerbung": {"setup": "Bewerbungssystem einrichten", "bearbeiten": "Bewerbungssystem bearbeiten",
                  "review": "Bewerbungen in Discord prüfen und entscheiden"},
    "rollen": {"setup": "Rollenvergabe einrichten", "bearbeiten": "Rollenvergabe bearbeiten"},
    "ticket": {"setup": "Tickets einrichten", "bearbeiten": "Tickets konfigurieren",
               "add": "Mitglieder zu Tickets hinzufügen", "remove": "Mitglieder aus Tickets entfernen",
               "open": "Tickets für andere Mitglieder erstellen", "info": "Ticket-System-Informationen ansehen",
               "manage": "Tickets über Schaltflächen verwalten"},
    "cc_insel": {"setup": "cc-insel-Anbindung einrichten"},
    "cc_ankuendigungen": {"setup": "CC-Ankündigungen einrichten"},
    "name": {"others": "Minecraft-Namen anderer Mitglieder ändern"},
    "abstimmung": {"link": "Abstimmungslink versenden"},
    "time": {"set": "Server-Zeitzone ändern"},
    "web": {"setup": "Web-Dashboard und WebAdmin-Rollen konfigurieren",
            "features": "Discord-Einrichtungsübersicht öffnen"},
    "wrapped": {"server": "Wrapped auf dem Server aktivieren oder pausieren"},
    "raid": {"moderation.add": "Moderator-Rollen hinzufügen", "moderation.remove": "Moderator-Rollen entfernen",
             "moderation.list": "Moderator-Rollen ansehen", "allow.add": "Raid-Ausnahme hinzufügen",
             "allow.remove": "Raid-Ausnahme entfernen", "allow.list": "Raid-Ausnahmen ansehen",
             "forbidden_count": "Gespeicherte Raid-Treffer zählen"},
    "context": {"warn": "Mit Kontextmenü verwarnen"},
    "event": {"setup": "Event einrichten", "bearbeiten": "Event-Einstellungen bearbeiten",
              "erstellen": "Event erstellen", "list": "Event-Follower ansehen", "edit": "Event bearbeiten"},
    "moderation": {"setup": "Moderation einrichten", "bearbeiten": "Moderation konfigurieren",
                   "timeout": "Timeout setzen", "untimeout": "Timeout aufheben",
                   "warn": "Verwarnen", "warnings": "Verwarnungen ansehen", "logs": "Moderationslogs ansehen"},
    "spieleabend": {"setup": "Spieleabend einrichten", "bearbeiten": "Spieleabend konfigurieren",
                    "loeschen": "Spieleabend löschen"},
    "voice": {"setup": "Voice Creator einrichten", "bearbeiten": "Voice Creator bearbeiten",
              "panel.manage": "Voice-Kanäle über das Panel verwalten",
              "panel.transfer": "Voice-Host über das Panel übertragen"},
    "welcomer": {"setup": "Willkommen einrichten", "bearbeiten": "Willkommen bearbeiten"},
    "level": {"setup": "Level einrichten", "bearbeiten": "Level konfigurieren",
              "reset": "Level zurücksetzen", "editxp": "XP bearbeiten", "debug": "Level-Diagnose ansehen"},
    "media": {"setup_media": "Medien einrichten", "bearbeiten": "Medien konfigurieren",
              "exportieren": "Medien exportieren"},
    "linkprotection": {"setup": "Linkschutz einrichten", "whitelist_add": "Domain freigeben",
                       "whitelist_remove": "Domain entfernen", "whitelist_list": "Domains ansehen",
                       "channel_add": "Kanal freigeben", "channel_remove": "Kanal entfernen",
                       "channel_list": "Kanäle ansehen", "user_allow": "Mitglied freigeben",
                       "user_remove": "Mitgliedsfreigabe entfernen", "user_list": "Mitgliedsfreigaben ansehen",
                       "role_allow": "Rolle freigeben", "role_remove": "Rollenfreigabe entfernen",
                       "role_list": "Rollenfreigaben ansehen", "approve": "Link-Anfragen freigeben"},
    "streamalerts": {"setup": "Streammeldungen einrichten", "bearbeiten": "Streammeldungen konfigurieren",
                     "add": "Stream hinzufügen", "edit": "Stream bearbeiten", "remove": "Stream entfernen",
              "toggle": "Stream umschalten", "list": "Streams ansehen",
                     "check": "Stream prüfen", "resend": "Meldung erneut senden"},
    "nachricht": {"liste": "Bearbeitbare Nachrichten auflisten", "neu": "Nachricht erstellen",
                  "bearbeiten": "Nachricht bearbeiten"},
    "geburtstag": {"setup": "Geburtstage einrichten", "bearbeiten": "Geburtstage konfigurieren"},
    "wordfilter": {"setup": "Wortfilter einrichten", "status": "Status ansehen", "test": "Filter testen",
                   "add": "Eintrag hinzufügen", "remove": "Eintrag entfernen", "enable": "Eintrag umschalten",
                   "setaction": "Aktion ändern", "list": "Einträge ansehen", "import": "Einträge importieren",
                   "clear": "Einträge löschen", "allow_add": "Ausnahme hinzufügen",
                   "allow_remove": "Ausnahme entfernen", "allow_list": "Ausnahmen ansehen"},
}
WEB_OPERATIONS = {
    "tickets.view": "Alle Tickets ansehen",
    "tickets.manage": "Alle Tickets bearbeiten und schließen",
    "applications.view": "Alle Bewerbungen ansehen",
    "applications.manage": "Bewerbungen bearbeiten und entscheiden",
    "moderation.view": "Moderationsprotokolle ansehen",
    "moderation.notes": "Moderationsnotizen hinzufügen",
}


def permission_catalog() -> dict[str, dict[str, str]]:
    groups = {}
    for category, features in SETUP_GROUPS.items():
        groups[f"Web · Setup · {category}"] = {
            f"web.setup.{feature.key}.{action}": f"{feature.name} · {verb}"
            for feature in features if feature.web and feature.key not in ADMIN_ONLY_SETUP
            for action, verb in (("view", "Ansehen"), ("edit", "Bearbeiten"))
        }
    groups["Web · Dashboard"] = {f"web.{key}": label for key, label in WEB_OPERATIONS.items()}
    groups["Discord · /setup"] = {"discord.setup": "Einrichtungsübersicht öffnen"}
    for group, commands in DISCORD_COMMANDS.items():
        groups[f"Discord · /{group}"] = {
            f"discord.{group}.{name}": label for name, label in commands.items()
        }
    return groups


PERMISSION_KEYS = frozenset(key for group in permission_catalog().values() for key in group) | {ALL_BOT_PERMISSIONS}


def valid_override(key: str) -> bool:
    return (key in PERMISSION_KEYS or
            (key.startswith(DENY_PREFIX) and key[len(DENY_PREFIX):] in PERMISSION_KEYS - {ALL_BOT_PERMISSIONS}))
_cache: dict[str, tuple[float, dict[str, set[str]]]] = {}
_lock = threading.RLock()
_TTL = 15


def invalidate_role_permissions(guild_id: str) -> None:
    with _lock:
        _cache.pop(str(guild_id), None)


def load_role_permissions(guild_id: str, *, fresh: bool = False) -> dict[str, set[str]]:
    """Read backend-only grants. Storage failures never grant access."""
    from bot.core.supabase_client import get_service_supabase

    guild_id = str(guild_id)
    with _lock:
        hit = _cache.get(guild_id)
        if not fresh and hit and time.monotonic() - hit[0] < _TTL:
            return {role: set(keys) for role, keys in hit[1].items()}
    rows = (get_service_supabase().table("guild_role_permissions")
            .select("role_id,permissions").eq("guild_id", guild_id).execute().data or [])
    grants = {}
    for row in rows:
        keys = row.get("permissions")
        if isinstance(keys, list):
            grants[str(row["role_id"])] = {key for key in keys if isinstance(key, str) and valid_override(key)}
    with _lock:
        _cache[guild_id] = (time.monotonic(), grants)
    return {role: set(keys) for role, keys in grants.items()}


def role_override(guild_id: str, role_ids, permission: str) -> bool | None:
    """Return an explicit dashboard override, or None to retain the original rule."""
    if permission not in PERMISSION_KEYS or not guild_id:
        return None
    try:
        grants = load_role_permissions(guild_id)
        entries = set().union(*(grants.get(str(role), set()) for role in {*role_ids, str(guild_id)}))
        if DENY_PREFIX + permission in entries:
            return False
        implied = {
            "web.tickets.view": "web.tickets.manage",
            "web.applications.view": "web.applications.manage",
            "web.moderation.view": "web.moderation.notes",
        }.get(permission)
        if permission.startswith("web.setup.") and permission.endswith(".view"):
            implied = permission[:-5] + ".edit"
        if permission in entries or (implied and implied in entries) or ALL_BOT_PERMISSIONS in entries:
            return True
        return None
    except Exception:
        log.warning("Rollenrechte für Server %s konnten nicht geladen werden", guild_id, exc_info=True)
        return None


def role_grants(guild_id: str, role_ids, permission: str, *, default: bool = False) -> bool:
    override = role_override(guild_id, role_ids, permission)
    return default if override is None else override


def save_role_permissions(guild_id: str, role_id: str, keys: list[str], actor_id: str) -> None:
    from datetime import datetime, timezone
    from bot.core.supabase_client import get_service_supabase

    if any(not valid_override(key) for key in keys):
        raise ValueError("Unbekannte Berechtigung.")
    table = get_service_supabase().table("guild_role_permissions")
    if keys:
        table.upsert({"guild_id": guild_id, "role_id": role_id,
                      "permissions": sorted(set(keys)), "updated_by": actor_id,
                      "updated_at": datetime.now(timezone.utc).isoformat()},
                     on_conflict="guild_id,role_id").execute()
    else:
        table.delete().eq("guild_id", guild_id).eq("role_id", role_id).execute()
    invalidate_role_permissions(guild_id)
