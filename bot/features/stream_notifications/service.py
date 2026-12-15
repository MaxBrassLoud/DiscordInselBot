"""Discord-side lifecycle, live-post refreshes and VOD links."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

import discord

from bot.utils.logger import get_logger

logger = get_logger("stream_notifications.service")

LIVE_PREFIX = "🔴 "
_nickname_locks: dict[tuple[int, int], asyncio.Lock] = {}


def _live_nickname(name: str) -> str:
    # Discord limits nicknames to 32 characters. Keep whole Unicode characters.
    budget = 32 - len(LIVE_PREFIX.encode("utf-16-le")) // 2
    result = ""
    for character in name:
        if len((result + character).encode("utf-16-le")) // 2 > budget:
            break
        result += character
    return LIVE_PREFIX + result


async def _sync_live_nickname(member: discord.Member, live: bool, *, legacy: bool = False) -> bool:
    """Persist the original nickname before changing it, including a missing nickname."""
    from .manager import StreamAccountManager

    key = (member.guild.id, member.id)
    lock = _nickname_locks.setdefault(key, asyncio.Lock())
    async with lock:
        guild_id, user_id = map(str, key)
        try:
            state = await _manager_call(StreamAccountManager.get_live_nickname_state, guild_id, user_id)
            current = member.nick
            if live:
                if state and current == state["applied_nick"]:
                    return True
                if state and current == state.get("original_nick"):
                    original = current  # A previous attempt stopped before the Discord edit.
                elif (legacy or state) and current and current.startswith(LIVE_PREFIX):
                    original = current[len(LIVE_PREFIX):] or None
                else:
                    original = current
                if current and current.startswith(LIVE_PREFIX):
                    applied = current
                    if not state and not legacy:
                        # The member already used this prefix independently.
                        original = current
                else:
                    applied = _live_nickname(current or member.display_name)
                if not await _manager_call(StreamAccountManager.save_live_nickname_state, {
                    "guild_id": guild_id, "user_id": user_id,
                    "original_nick": original, "applied_nick": applied,
                }):
                    return False
                if current != applied:
                    await member.edit(nick=applied, reason="Stream-Notifier: Stream gestartet")
                return True

            if state:
                if current == state["applied_nick"]:
                    target = state.get("original_nick")
                elif current and current.startswith(LIVE_PREFIX):
                    target = current[len(LIVE_PREFIX):] or None
                else:
                    target = current  # Preserve a nickname changed while live.
                if current != target:
                    await member.edit(nick=target, reason="Stream-Notifier: Stream beendet")
                return await _manager_call(StreamAccountManager.delete_live_nickname_state, guild_id, user_id)
            if legacy and current and current.startswith(LIVE_PREFIX):
                await member.edit(nick=current[len(LIVE_PREFIX):] or None, reason="Stream-Notifier: Stream beendet")
            return True
        except Exception as exc:
            logger.warning("[service] Live-Namen für %s synchronisieren fehlgeschlagen: %s", member.id, exc)
            return False


async def reconcile_live_members(bot: discord.Client) -> None:
    """Repair live roles and nicknames after checks, including after downtime."""
    from .manager import StreamAccountManager

    accounts = await _manager_call(StreamAccountManager.get_linked_accounts_for_reconciliation)
    states = await _manager_call(StreamAccountManager.get_live_nickname_states)
    if accounts is None or states is None:
        return
    members: dict[tuple[str, str], dict[str, bool]] = {}
    for account in accounts:
        key = (str(account["guild_id"]), str(account["discord_user_id"]))
        entry = members.setdefault(key, {"live": False, "legacy": False})
        entry["live"] |= bool(account.get("is_live") and account.get("enabled", True)
                              and account.get("invitation_status") == "accepted")
        entry["legacy"] |= bool(account.get("nickname_prefix_applied"))
    state_members = set()
    for state in states:
        key = (str(state["guild_id"]), str(state["user_id"]))
        state_members.add(key)
        members.setdefault(key, {"live": False, "legacy": False})
    configs: dict[str, dict[str, Any]] = {}
    for (guild_id, user_id), entry in members.items():
        guild, member = _guild_and_member(bot, guild_id, user_id)
        if not guild or not member:
            continue
        if guild_id not in configs:
            configs[guild_id] = await _get_config(guild_id)
        role = _role(guild, configs[guild_id].get("live_role_id"))
        if role:
            if entry["live"]:
                await _add_role(member, role, "Stream-Notifier: Live-Status synchronisiert")
            else:
                await _remove_role(member, role, "Stream-Notifier: Live-Status synchronisiert")
        if not (entry["live"] or entry["legacy"] or (guild_id, user_id) in state_members):
            continue
        if await _sync_live_nickname(member, entry["live"], legacy=entry["legacy"]) and entry["legacy"] and not entry["live"]:
            for account in accounts:
                if (str(account["guild_id"]), str(account["discord_user_id"])) == (guild_id, user_id) and account.get("nickname_prefix_applied"):
                    await _manager_call(StreamAccountManager.update_account, account["id"], {"nickname_prefix_applied": False})


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _guild_and_member(
    bot: discord.Client, guild_id: Any, user_id: Any
) -> tuple[Optional[discord.Guild], Optional[discord.Member]]:
    guild_id_int = _as_int(guild_id)
    guild = bot.get_guild(guild_id_int) if guild_id_int else None
    user_id_int = _as_int(user_id)
    return guild, (guild.get_member(user_id_int) if guild and user_id_int else None)


def _role(guild: discord.Guild, role_id: Any) -> Optional[discord.Role]:
    role_id_int = _as_int(role_id)
    return guild.get_role(role_id_int) if role_id_int else None


async def _manager_call(method, *args, **kwargs):
    return await asyncio.to_thread(method, *args, **kwargs)


async def _get_config(guild_id: Any) -> dict[str, Any]:
    from .manager import StreamAccountManager

    return await _manager_call(StreamAccountManager.get_config, str(guild_id))


async def _add_role(member: discord.Member, role: discord.Role, reason: str) -> bool:
    if role in member.roles:
        return True
    try:
        await member.add_roles(role, reason=reason)
        return True
    except discord.Forbidden:
        logger.warning("[service] Fehlende Rollenrechte für %s (%s)", member, role.id)
    except discord.HTTPException as exc:
        logger.warning("[service] Rolle %s vergeben fehlgeschlagen: %s", role.id, exc)
    return False


async def _remove_role(member: discord.Member, role: discord.Role, reason: str) -> bool:
    if role not in member.roles:
        return True
    try:
        await member.remove_roles(role, reason=reason)
        return True
    except discord.Forbidden:
        logger.warning("[service] Fehlende Rollenrechte für %s (%s)", member, role.id)
    except discord.HTTPException as exc:
        logger.warning("[service] Rolle %s entziehen fehlgeschlagen: %s", role.id, exc)
    return False


async def activate_account(bot: discord.Client, account: dict[str, Any]) -> bool:
    """Give permanent/live roles after the linked user accepted the invitation."""
    if not account.get("discord_user_id"):
        return True
    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    if not guild or not member:
        return False
    config = await _get_config(account["guild_id"])
    ok = True
    if account.get("alert_enabled") is not False:
        streamer_role = _role(guild, config.get("streamer_role_id"))
        if streamer_role:
            ok = await _add_role(member, streamer_role, "Stream-Notifier: Einladung angenommen") and ok
    if account.get("is_live"):
        live_role = _role(guild, config.get("live_role_id"))
        if live_role:
            ok = await _add_role(member, live_role, "Stream-Notifier: Stream ist live") and ok
        ok = await _sync_live_nickname(member, True) and ok
    return ok


async def deactivate_account(bot: discord.Client, account: dict[str, Any]) -> bool:
    """Remove roles only if no other linked stream still owns them."""
    if not account.get("discord_user_id"):
        return True
    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    if not guild or not member:
        return True
    from .manager import StreamAccountManager

    config = await _get_config(account["guild_id"])
    keep_streamer = await _manager_call(StreamAccountManager.user_has_other_streamer_account, account)
    keep_live = await _manager_call(StreamAccountManager.user_has_other_live_account, account)
    ok = True
    if not keep_streamer:
        role = _role(guild, config.get("streamer_role_id"))
        if role:
            ok = await _remove_role(member, role, "Stream-Notifier: Account entfernt") and ok
    if not keep_live:
        role = _role(guild, config.get("live_role_id"))
        if role:
            ok = await _remove_role(member, role, "Stream-Notifier: Account entfernt") and ok
        ok = await _sync_live_nickname(member, False, legacy=bool(account.get("nickname_prefix_applied"))) and ok
    return ok


async def set_alert_mode(bot: discord.Client, account: dict[str, Any], enabled: bool) -> bool:
    """Reconcile the permanent streamer role after changing public alerts."""
    if not account.get("discord_user_id"):
        return True
    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    if not guild or not member:
        return False
    config = await _get_config(account["guild_id"])
    role = _role(guild, config.get("streamer_role_id"))
    if not role:
        return True
    if enabled:
        return await _add_role(member, role, "Stream-Notifier: Alerts aktiviert")
    from .manager import StreamAccountManager

    if await _manager_call(StreamAccountManager.user_has_other_streamer_account, account):
        return True
    return await _remove_role(member, role, "Stream-Notifier: Alerts deaktiviert")


def _platform_name(account: dict[str, Any]) -> str:
    return "Twitch" if account.get("platform") == "twitch" else "YouTube"


def _stream_view(stream_url: Optional[str]) -> Optional[discord.ui.View]:
    if not stream_url:
        return None
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Stream öffnen", url=stream_url, emoji="📺"))
    return view


def _recording_view(recording_url: Optional[str]) -> Optional[discord.ui.View]:
    if not recording_url:
        return None
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label="Aufzeichnung ansehen", url=recording_url, emoji="▶️"))
    return view


def _live_embed(
    account: dict[str, Any], live_status: Any, member: Optional[discord.Member], started_at: str
) -> discord.Embed:
    account_name = account.get("account_name") or account.get("account_id")
    stream_url = live_status.url or account.get("last_stream_url") or account.get("stream_url")
    started = _as_datetime(started_at) or datetime.now(timezone.utc)
    embed = discord.Embed(
        title=f"🔴 {live_status.title or f'{account_name} ist live!'}",
        url=stream_url,
        description=f"**{account_name}** ist jetzt auf {_platform_name(account)} live.",
        color=discord.Color.red(),
        timestamp=started,
    )
    embed.add_field(name="Plattform", value=_platform_name(account), inline=True)
    embed.add_field(name="Live seit", value=f"<t:{int(started.timestamp())}:R>", inline=True)
    viewers = live_status.viewer_count
    if viewers is None:
        viewers = account.get("last_viewer_count")
    embed.add_field(
        name="Aktuelle Zuschauer",
        value=str(viewers) if viewers is not None else "nicht verfügbar",
        inline=True,
    )
    if live_status.thumbnail:
        embed.set_image(url=live_status.thumbnail)
    if member:
        embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    return embed


def _offline_embed(account: dict[str, Any], member: Optional[discord.Member]) -> discord.Embed:
    account_name = account.get("account_name") or account.get("account_id")
    started = _as_datetime(account.get("live_since") or account.get("last_stream_started_at"))
    ended = _as_datetime(account.get("stream_ended_at")) or datetime.now(timezone.utc)
    title = account.get("last_stream_title") or f"{account_name} war live"
    embed = discord.Embed(
        title=f"⚫ Stream beendet · {title}",
        url=account.get("recording_url") or account.get("last_stream_url"),
        description=f"Der Stream von **{account_name}** auf {_platform_name(account)} ist beendet.",
        color=discord.Color.dark_grey(),
        timestamp=ended,
    )
    embed.add_field(name="Beendet", value=f"<t:{int(ended.timestamp())}:R>", inline=True)
    if started:
        duration = max(0, int((ended - started).total_seconds()))
        hours, remainder = divmod(duration, 3600)
        minutes = remainder // 60
        embed.add_field(name="Dauer", value=f"{hours} Std. {minutes:02d} Min.", inline=True)
    if account.get("last_viewer_count") is not None:
        embed.add_field(name="Zuletzt gesehen", value=str(account["last_viewer_count"]), inline=True)
    if account.get("recording_url"):
        embed.add_field(name="Aufzeichnung", value="Über den Button unten ansehen.", inline=False)
    elif account.get("recording_checked_at"):
        embed.add_field(name="Aufzeichnung", value="Noch keine öffentliche Aufzeichnung gefunden.", inline=False)
    if member:
        embed.set_author(name=member.display_name, icon_url=member.display_avatar.url)
    return embed


async def _fetch_live_message(bot: discord.Client, account: dict[str, Any]) -> Optional[discord.Message]:
    guild, _ = _guild_and_member(bot, account.get("guild_id"), None)
    channel_id = _as_int(account.get("live_message_channel_id"))
    message_id = _as_int(account.get("live_message_id"))
    if not guild or not channel_id or not message_id:
        return None
    channel = guild.get_channel(channel_id)
    if not channel or not hasattr(channel, "fetch_message"):
        return None
    try:
        return await channel.fetch_message(message_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None


async def _send_live_alert(
    channel: Any,
    account: dict[str, Any],
    live_status: Any,
    config: dict[str, Any],
    member: Optional[discord.Member],
    started_at: str,
) -> Optional[discord.Message]:
    mention_role_id = config.get("mention_role_id")
    try:
        return await channel.send(
            content=f"<@&{mention_role_id}>" if mention_role_id else None,
            embed=_live_embed(account, live_status, member, started_at),
            view=_stream_view(live_status.url or account.get("stream_url")),
            allowed_mentions=discord.AllowedMentions(
                everyone=False, users=False, roles=bool(mention_role_id), replied_user=False
            ),
        )
    except (discord.Forbidden, discord.HTTPException) as exc:
        logger.error("[service] Live-Alert für Account %s fehlgeschlagen: %s", account.get("id"), exc)
        return None


async def handle_live_transition(bot: discord.Client, account: dict[str, Any], live_status: Any) -> None:
    """Start one live post, then persist its reference for later edits.

    The database transition is claimed before any Discord side effect.  A
    second checker that observes the old account snapshot therefore cannot
    create another message while the stream remains live.
    """
    from .manager import StreamAccountManager, utcnow_iso

    started_at = utcnow_iso()
    claimed = await _manager_call(
        StreamAccountManager.claim_live_transition, account["id"], started_at
    )
    if not claimed:
        logger.debug("[service] Live-Übergang für Account %s wurde bereits verarbeitet", account["id"])
        return

    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    config = await _get_config(account["guild_id"])
    if guild and member:
        live_role = _role(guild, config.get("live_role_id"))
        if live_role:
            await _add_role(member, live_role, "Stream-Notifier: Stream gestartet")
        await _sync_live_nickname(member, True, legacy=bool(account.get("nickname_prefix_applied")))

    message = None
    if guild and account.get("alert_enabled") is not False and config.get("enabled", True) is not False:
        channel_id = _as_int(account.get("channel_id") or config.get("channel_id"))
        channel = guild.get_channel(channel_id) if channel_id else None
        if channel and hasattr(channel, "send"):
            message = await _send_live_alert(channel, account, live_status, config, member, started_at)
        elif channel_id:
            logger.warning("[service] Alert-Kanal %s in Guild %s nicht gefunden", channel_id, guild.id)

    saved = await _manager_call(StreamAccountManager.update_account, account["id"], {
        "is_live": True,
        "live_since": started_at,
        "live_role_given": bool(member and config.get("live_role_id")),
        "live_message_id": str(message.id) if message else None,
        "live_message_channel_id": str(message.channel.id) if message else None,
        "last_stream_url": live_status.url or account.get("stream_url"),
        "last_stream_title": live_status.title,
        "last_stream_started_at": started_at,
        "last_viewer_count": live_status.viewer_count,
        "stream_ended_at": None,
        "recording_url": None,
        "recording_checked_at": None,
    })
    if not saved:
        # Do not retry the Discord send: that would create a duplicate alert.
        # The account stays live and can be reconciled safely on a later check.
        logger.error("[service] Live-Post-Referenz für Account %s konnte nicht gespeichert werden", account["id"])


async def refresh_live_message(bot: discord.Client, account: dict[str, Any], live_status: Any) -> None:
    """Edit the existing alert; no recurring messages or repeated pings."""
    from .manager import StreamAccountManager

    started_at = account.get("live_since") or datetime.now(timezone.utc).isoformat()
    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    message = await _fetch_live_message(bot, account)
    if message:
        try:
            await message.edit(
                embed=_live_embed(account, live_status, member, started_at),
                view=_stream_view(live_status.url or account.get("last_stream_url") or account.get("stream_url")),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            logger.info("[service] Live-Post für Account %s nicht aktualisierbar: %s", account["id"], exc)
            message = None
    updates = {
        "last_stream_url": live_status.url or account.get("last_stream_url") or account.get("stream_url"),
        "last_stream_title": live_status.title or account.get("last_stream_title"),
        "last_viewer_count": (
            live_status.viewer_count
            if live_status.viewer_count is not None
            else account.get("last_viewer_count")
        ),
    }
    if not message and account.get("live_message_id"):
        updates.update({"live_message_id": None, "live_message_channel_id": None})
    await _manager_call(StreamAccountManager.update_account, account["id"], updates)


async def handle_offline_transition(
    bot: discord.Client, account: dict[str, Any], recording_url: Optional[str] = None
) -> None:
    """Grey out the same alert post and remove the temporary live role."""
    from .manager import StreamAccountManager, utcnow_iso

    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    nickname_cleared = False
    if guild and member:
        keep_live = await _manager_call(StreamAccountManager.user_has_other_live_account, account)
        if not keep_live:
            config = await _get_config(account["guild_id"])
            live_role = _role(guild, config.get("live_role_id"))
            if live_role:
                await _remove_role(member, live_role, "Stream-Notifier: Stream beendet")
            nickname_cleared = await _sync_live_nickname(
                member, False, legacy=bool(account.get("nickname_prefix_applied"))
            )

    ended_at = utcnow_iso()
    offline_account = {
        **account,
        "stream_ended_at": ended_at,
        "recording_url": recording_url or account.get("recording_url"),
        "recording_checked_at": ended_at,
    }
    message = await _fetch_live_message(bot, offline_account)
    if message:
        try:
            await message.edit(
                embed=_offline_embed(offline_account, member),
                view=_recording_view(offline_account.get("recording_url")),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            logger.info("[service] Offline-Post für Account %s nicht aktualisierbar: %s", account["id"], exc)

    await _manager_call(StreamAccountManager.update_account, account["id"], {
        "is_live": False,
        "live_since": None,
        "live_role_given": False,
        **({"nickname_prefix_applied": False} if nickname_cleared else {}),
        # Message references are valid only for the current live session.
        # The post is edited above once, then the next stream starts fresh.
        "live_message_id": None,
        "live_message_channel_id": None,
        "stream_ended_at": ended_at,
        "recording_url": recording_url or account.get("recording_url"),
        "recording_checked_at": ended_at,
    })


async def attach_recording(bot: discord.Client, account: dict[str, Any], recording_url: str) -> None:
    """Attach a VOD discovered after the stream ended to the grey live post."""
    from .manager import StreamAccountManager

    updated = {**account, "recording_url": recording_url, "recording_checked_at": datetime.now(timezone.utc).isoformat()}
    guild, member = _guild_and_member(bot, account.get("guild_id"), account.get("discord_user_id"))
    message = await _fetch_live_message(bot, updated)
    if message:
        try:
            await message.edit(
                embed=_offline_embed(updated, member),
                view=_recording_view(recording_url),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
            logger.info("[service] VOD-Post für Account %s nicht aktualisierbar: %s", account["id"], exc)
    await _manager_call(StreamAccountManager.update_account, account["id"], {
        "recording_url": recording_url,
        "recording_checked_at": updated["recording_checked_at"],
    })
