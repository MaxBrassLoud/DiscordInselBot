"""Persistence boundary for stream notifications.

The Supabase client used by this project is synchronous. Callers in the
Discord event loop therefore run these methods through ``asyncio.to_thread``.
Keeping all SQL-shaped operations here makes the notifier testable and stops
command handlers from having to know invitation or state defaults.
"""
from __future__ import annotations

import errno
import random
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx

from bot.core.supabase_client import get_supabase
from bot.utils.logger import get_logger

logger = get_logger("stream_notifications.manager")

INVITATION_TTL_HOURS = 7 * 24
ACTIVE_INVITATION_STATUS = "accepted"
UPDATE_ATTEMPTS = 3


def _is_temporary_resource_error(exc: BaseException) -> bool:
    """Recognise EAGAIN even when the HTTP client wraps the OS error."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError) and current.errno in {
            errno.EAGAIN, errno.EWOULDBLOCK, errno.EPIPE, errno.ECONNRESET,
            errno.ETIMEDOUT,
        }:
            return True
        current = current.__cause__ or current.__context__
    return False


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def initial_invitation_status(discord_user_id: Optional[str]) -> str:
    """External channels are active immediately; linked users opt in by DM."""
    return "pending" if discord_user_id else ACTIVE_INVITATION_STATUS


def _all_rows(table: str, *order_columns: str) -> list[dict[str, Any]]:
    rows = []
    while True:
        query = get_supabase().table(table).select("*")
        for column in order_columns:
            query = query.order(column)
        page = list(query.range(len(rows), len(rows) + 999).execute().data or [])
        rows.extend(page)
        if len(page) < 1000:
            return rows


class StreamAccountManager:
    # Nicknames are stored per member because one member can link several channels.
    @staticmethod
    def get_live_nickname_state(guild_id: str, user_id: str) -> dict[str, Any] | None:
        # Propagate read errors so a failed read cannot overwrite the original nick.
        result = get_supabase().table("stream_live_nicknames").select("*").eq(
            "guild_id", str(guild_id)
        ).eq("user_id", str(user_id)).limit(1).execute()
        return dict(result.data[0]) if result.data else None

    @staticmethod
    def get_live_nickname_states() -> list[dict[str, Any]] | None:
        try:
            return _all_rows("stream_live_nicknames", "guild_id", "user_id")
        except Exception as exc:
            logger.error("[manager] Live-Namen laden: %s", exc)
            return None

    @staticmethod
    def save_live_nickname_state(state: dict[str, Any]) -> bool:
        try:
            get_supabase().table("stream_live_nicknames").upsert(
                state, on_conflict="guild_id,user_id"
            ).execute()
            return True
        except Exception as exc:
            logger.error("[manager] Live-Namen speichern: %s", exc)
            return False

    @staticmethod
    def delete_live_nickname_state(guild_id: str, user_id: str) -> bool:
        try:
            get_supabase().table("stream_live_nicknames").delete().eq(
                "guild_id", str(guild_id)
            ).eq("user_id", str(user_id)).execute()
            return True
        except Exception as exc:
            logger.error("[manager] Live-Namen löschen: %s", exc)
            return False

    @staticmethod
    def get_linked_accounts_for_reconciliation() -> list[dict[str, Any]] | None:
        """Include paused accounts so stale live roles can also be removed."""
        try:
            return [row for row in _all_rows("stream_notifications_accounts", "id")
                    if row.get("discord_user_id")]
        except Exception as exc:
            logger.error("[manager] Verknüpfte Accounts laden: %s", exc)
            return None

    # Configuration ---------------------------------------------------------
    @staticmethod
    def get_config(guild_id: str) -> dict[str, Any]:
        try:
            result = (
                get_supabase()
                .table("stream_notifications_config")
                .select("*")
                .eq("guild_id", str(guild_id))
                .limit(1)
                .execute()
            )
            return dict(result.data[0]) if result.data else {}
        except Exception as exc:
            logger.error("[manager] config laden: %s", exc)
            return {}

    @staticmethod
    def upsert_config(guild_id: str, fields: dict[str, Any]) -> bool:
        try:
            client = get_supabase()
            payload = {**fields, "guild_id": str(guild_id)}
            existing = (
                client.table("stream_notifications_config")
                .select("id")
                .eq("guild_id", str(guild_id))
                .limit(1)
                .execute()
            )
            if existing.data:
                client.table("stream_notifications_config").update(payload).eq(
                    "guild_id", str(guild_id)
                ).execute()
            else:
                client.table("stream_notifications_config").insert(payload).execute()
            return True
        except Exception as exc:
            logger.error("[manager] config speichern: %s", exc)
            return False

    # Accounts --------------------------------------------------------------
    @staticmethod
    def list_accounts(guild_id: str) -> list[dict[str, Any]]:
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .select("*")
                .eq("guild_id", str(guild_id))
                .order("added_at", desc=False)
                .execute()
            )
            return list(result.data or [])
        except Exception as exc:
            logger.error("[manager] Accounts laden: %s", exc)
            return []

    @staticmethod
    def get_account(account_id: int) -> Optional[dict[str, Any]]:
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .select("*")
                .eq("id", int(account_id))
                .limit(1)
                .execute()
            )
            return dict(result.data[0]) if result.data else None
        except Exception as exc:
            logger.error("[manager] Account %s laden: %s", account_id, exc)
            return None

    @staticmethod
    def get_accounts_for_discord_user(
        guild_id: str, discord_user_id: str
    ) -> list[dict[str, Any]]:
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .select("*")
                .eq("guild_id", str(guild_id))
                .eq("discord_user_id", str(discord_user_id))
                .order("added_at", desc=True)
                .execute()
            )
            return list(result.data or [])
        except Exception as exc:
            logger.error("[manager] User-Accounts laden: %s", exc)
            return []

    @staticmethod
    def get_active_accounts() -> list[dict[str, Any]]:
        """All opted-in/directly-active accounts across guilds."""
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .select("*")
                .eq("invitation_status", ACTIVE_INVITATION_STATUS)
                .execute()
            )
            return [row for row in (result.data or []) if row.get("enabled", True) is not False]
        except Exception as exc:
            logger.error("[manager] Aktive Accounts laden: %s", exc)
            return []

    @staticmethod
    def get_pending_invitations() -> list[dict[str, Any]]:
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .select("*")
                .eq("invitation_status", "pending")
                .execute()
            )
            return list(result.data or [])
        except Exception as exc:
            logger.error("[manager] Offene Einladungen laden: %s", exc)
            return []

    @staticmethod
    def create_account(
        *,
        guild_id: str,
        platform: str,
        account_id: str,
        account_name: str,
        stream_url: str,
        discord_user_id: Optional[str],
        alert_enabled: bool,
        alert_channel_id: Optional[str],
        added_by: str,
    ) -> Optional[dict[str, Any]]:
        user_id = str(discord_user_id) if discord_user_id else None
        status = initial_invitation_status(user_id)
        expires = None
        token = None
        if status == "pending":
            token = secrets.token_urlsafe(32)
            expires = (
                datetime.now(timezone.utc) + timedelta(hours=INVITATION_TTL_HOURS)
            ).isoformat()

        payload = {
            "guild_id": str(guild_id),
            "platform": platform,
            "account_id": account_id,
            "account_name": account_name,
            "stream_url": stream_url,
            "channel_id": alert_channel_id,
            "discord_user_id": user_id,
            "alert_enabled": bool(alert_enabled),
            "enabled": True,
            "added_by": str(added_by),
            "invitation_status": status,
            "invitation_token": token,
            "invitation_expires_at": expires,
            "is_live": False,
            "live_role_given": False,
            "streamer_role_given": False,
        }
        try:
            result = get_supabase().table("stream_notifications_accounts").insert(payload).execute()
            return dict(result.data[0]) if result.data else None
        except Exception as exc:
            logger.error("[manager] Account anlegen: %s", exc)
            return None

    @staticmethod
    def update_account(account_id: int, fields: dict[str, Any]) -> bool:
        if not fields:
            return True
        for attempt in range(UPDATE_ATTEMPTS):
            try:
                get_supabase().table("stream_notifications_accounts").update(fields).eq(
                    "id", int(account_id)
                ).execute()
                return True
            except Exception as exc:
                if (isinstance(exc, httpx.TransportError) or _is_temporary_resource_error(exc)) and attempt < UPDATE_ATTEMPTS - 1:
                    # This synchronous method runs in a worker thread. Spread retries
                    # across concurrent checks to avoid another burst of requests.
                    time.sleep(random.uniform(0.1, 0.3) * (2 ** attempt))
                    continue
                logger.exception("[manager] Account %s aktualisieren: %s", account_id, exc)
                return False
        return False

    @staticmethod
    def claim_live_transition(account_id: int, started_at: str) -> bool:
        """Atomically reserve an offline -> live transition.

        The Discord alert is sent only by the worker that successfully changes
        ``is_live`` from false to true.  This prevents duplicate alerts when
        two bot processes (or overlapping checks) see the same offline row.
        The message reference is written immediately after Discord returns the
        message ID.
        """
        try:
            result = (
                get_supabase()
                .table("stream_notifications_accounts")
                .update({
                    "is_live": True,
                    "live_since": started_at,
                    "live_message_id": None,
                    "live_message_channel_id": None,
                })
                .eq("id", int(account_id))
                .eq("is_live", False)
                .select("id")
                .execute()
            )
            return bool(result.data)
        except Exception as exc:
            logger.error("[manager] Live-Übergang für Account %s reservieren: %s", account_id, exc)
            return False

    @staticmethod
    def delete_account(account_id: int) -> bool:
        try:
            get_supabase().table("stream_notifications_accounts").delete().eq(
                "id", int(account_id)
            ).execute()
            return True
        except Exception as exc:
            logger.error("[manager] Account %s löschen: %s", account_id, exc)
            return False

    # Invitation lifecycle --------------------------------------------------
    @staticmethod
    def issue_new_invitation_token(account_id: int) -> Optional[str]:
        token = secrets.token_urlsafe(32)
        expires = (
            datetime.now(timezone.utc) + timedelta(hours=INVITATION_TTL_HOURS)
        ).isoformat()
        ok = StreamAccountManager.update_account(account_id, {
            "invitation_status": "pending",
            "invitation_token": token,
            "invitation_expires_at": expires,
        })
        return token if ok else None

    @staticmethod
    def is_expired(account: dict[str, Any]) -> bool:
        value = account.get("invitation_expires_at")
        if not value:
            return False
        try:
            expires_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            return expires_at <= datetime.now(timezone.utc)
        except (TypeError, ValueError):
            return False

    # Role ownership --------------------------------------------------------
    @staticmethod
    def user_has_other_streamer_account(account: dict[str, Any]) -> bool:
        """Whether removing this account must retain the permanent role."""
        user_id = account.get("discord_user_id")
        if not user_id:
            return False
        for other in StreamAccountManager.get_accounts_for_discord_user(
            str(account["guild_id"]), str(user_id)
        ):
            if other.get("id") == account.get("id"):
                continue
            if (
                other.get("invitation_status") == ACTIVE_INVITATION_STATUS
                and other.get("alert_enabled") is not False
                and other.get("enabled", True) is not False
            ):
                return True
        return False

    @staticmethod
    def user_has_other_live_account(account: dict[str, Any]) -> bool:
        """Whether removing the current live marker must retain the live role."""
        user_id = account.get("discord_user_id")
        if not user_id:
            return False
        for other in StreamAccountManager.get_accounts_for_discord_user(
            str(account["guild_id"]), str(user_id)
        ):
            if (other.get("id") != account.get("id") and other.get("is_live")
                    and other.get("enabled", True) is not False
                    and other.get("invitation_status") == ACTIVE_INVITATION_STATUS):
                return True
        return False
