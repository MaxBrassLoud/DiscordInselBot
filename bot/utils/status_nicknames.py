"""Coordinate stream and voice-wait indicators on a single Discord nickname."""
import asyncio

from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger

logger = get_logger("status_nicknames")
LIVE_PREFIX = "🔴 "
WAIT_PREFIX = "🟠 "
_locks = {}


def _wait_state(guild_id, user_id):
    rows = (get_service_supabase().table("voice_wait_states").select("*")
            .eq("server_id", guild_id).eq("user_id", user_id).execute().data)
    return rows[0] if rows else None


def _save_wait_nick(guild_id, user_id, original, applied):
    (get_service_supabase().table("voice_wait_states")
     .update({"original_nick": original, "applied_nick": applied})
     .eq("server_id", guild_id).eq("user_id", user_id).execute())


def prefixed(prefix, name):
    result = ""
    for character in name:
        if len((prefix + result + character).encode("utf-16-le")) // 2 > 32:
            break
        result += character
    return prefix + result


async def sync_status_nickname(member, *, live=None, waiting=None, legacy=False):
    from bot.features.stream_notifications.manager import StreamAccountManager

    key = (member.guild.id, member.id)
    async with _locks.setdefault(key, asyncio.Lock()):
        guild_id, user_id = map(str, key)
        try:
            stream = await asyncio.to_thread(StreamAccountManager.get_live_nickname_state, guild_id, user_id)
            wait = await asyncio.to_thread(_wait_state, guild_id, user_id)
            current = member.nick
            live_active = bool(stream) if live is None else live
            wait_active = bool(wait and wait["active"]) if waiting is None else waiting

            if stream and current in (stream.get("applied_nick"), stream.get("original_nick")):
                original = stream.get("original_nick")
            elif wait and wait.get("applied_nick") and current == wait["applied_nick"]:
                original = wait.get("original_nick")
            elif current and current.startswith(LIVE_PREFIX) and (stream or legacy):
                original = current[len(LIVE_PREFIX):] or None
            else:
                original = current

            name = original or getattr(member, "name", None) or member.display_name
            target = prefixed(LIVE_PREFIX, name) if live_active else (
                prefixed(WAIT_PREFIX, name) if wait_active else original
            )
            if not stream and not wait and current and current.startswith(LIVE_PREFIX) and live_active and not legacy:
                target = current
            if not stream and wait and not wait.get("applied_nick") and current and current.startswith(WAIT_PREFIX) and wait_active and not live_active:
                target = current
            # Save the original before editing Discord, so a restart can recover it.
            if live_active:
                saved = await asyncio.to_thread(StreamAccountManager.save_live_nickname_state, {
                    "guild_id": guild_id, "user_id": user_id,
                    "original_nick": original, "applied_nick": target,
                })
                if not saved:
                    return False
            if wait:
                await asyncio.to_thread(_save_wait_nick, guild_id, user_id, original,
                                        target if wait_active and not live_active else None)
            if current != target:
                await member.edit(nick=target, reason="Voice/Stream Statusanzeige")
            if stream and not live_active:
                return await asyncio.to_thread(StreamAccountManager.delete_live_nickname_state, guild_id, user_id)
            return True
        except Exception:
            logger.exception("Namensstatus für %s konnte nicht synchronisiert werden.", member.id)
            return False
