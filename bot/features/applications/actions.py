"""Gemeinsame, serialisierte Aktionen für Discord und die Ticket-API."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from weakref import WeakValueDictionary

import discord

from .manager import ApplicationManager, load_application, update_application


@dataclass(frozen=True)
class ApiActor:
    display_name: str
    display_avatar = None

    @property
    def id(self) -> str:
        return "api:" + self.display_name

    @property
    def mention(self) -> str:
        return "@" + self.display_name


class TicketActionError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


_locks: WeakValueDictionary = WeakValueDictionary()


def ticket_status(app: dict) -> str:
    if app.get("status") not in ("open", "accepted", "rejected", "closed"):
        raise TicketActionError("ungueltiger_status", "Unbekannter Bewerbungsstatus.")
    if app.get("status") == "rejected":
        return "abgelehnt"
    if app.get("channel_closed_at") or app.get("status") == "closed":
        return "geschlossen"
    if app.get("status") == "accepted":
        return "angenommen"
    return "uebernommen" if app.get("claimed_by") else "offen"


def actor_name(value, guild=None) -> str | None:
    if not value:
        return None
    value = str(value)
    if value.startswith("api:"):
        return value[4:]
    member = guild.get_member(int(value)) if guild and value.isdigit() else None
    return member.display_name if member else value


def ticket_actor(app, guild=None):
    status = ticket_status(app)
    if status == "geschlossen":
        value = app.get("channel_closed_by") or app.get("closed_by")
    elif status in ("angenommen", "abgelehnt"):
        value = app.get("closed_by")
    else:
        value = app.get("claimed_by")
    return actor_name(value, guild)


async def perform_action(*, action: str, app: dict, guild, channel, actor, cfg: dict,
                         bot, reason: str | None = None, control_message=None, staff_override=False) -> dict:
    """Alle Aufrufer laufen auf dem Discord-Loop. Zustand unter dem Lock neu laden."""
    key = (str(app["server_id"]), int(app["app_id"]))
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        current = load_application(*key)
        if not current or str(current.get("channel_id")) != str(channel.id):
            raise TicketActionError("ticket_unbekannt", "Bewerbung nicht gefunden.")
        if str(guild.id) != key[0] or str(channel.guild.id) != key[0]:
            raise TicketActionError("ticket_unbekannt", "Bewerbung nicht gefunden.")
        status = ticket_status(current)
        if action == "uebernehmen":
            claimed = str(current.get("claimed_by") or "")
            human_override = claimed.startswith("api:") and not isinstance(actor, ApiActor)
            if status != "offen" and not (status == "uebernommen" and human_override):
                raise TicketActionError("schon_uebernommen" if status == "uebernommen" else "ungueltiger_status",
                                        "Die Bewerbung wurde bereits übernommen." if status == "uebernommen"
                                        else "Die Bewerbung ist nicht mehr offen.")
            update_application(*key, {"claimed_by": str(actor.id)})
            await channel.send(f"✅ {actor.mention} hat die Bewerbung übernommen.",
                               allowed_mentions=discord.AllowedMentions.none())
            await _refresh_control(current, channel, cfg, bot, str(actor.id), control_message)
        elif action == "abgeben":
            if status != "uebernommen":
                raise TicketActionError("ungueltiger_status", "Die Bewerbung ist nicht übernommen.")
            if not staff_override and str(current.get("claimed_by")) != str(actor.id):
                raise TicketActionError("keine_berechtigung", "Nur der Bearbeiter kann die Bewerbung freigeben.")
            update_application(*key, {"claimed_by": None})
            await channel.send("🔄 Bewerbung freigegeben.")
            await _refresh_control(current, channel, cfg, bot, None, control_message)
        elif action in ("annehmen", "ablehnen"):
            if status not in ("offen", "uebernommen"):
                raise TicketActionError("ungueltiger_status", "Die Bewerbung ist nicht mehr offen.")
            if action == "annehmen":
                await ApplicationManager.accept_application(guild, channel, current, actor, cfg, bot)
            else:
                if not reason or not reason.strip():
                    raise TicketActionError("grund_fehlt", "Ein Ablehnungsgrund ist erforderlich.")
                await ApplicationManager.reject_application(guild, channel, current, actor, reason, cfg)
        elif action == "schliessen":
            pending_rejection = status == "abgelehnt" and not current.get("channel_closed_at")
            if status not in ("offen", "uebernommen", "angenommen") and not pending_rejection:
                raise TicketActionError("ungueltiger_status", "Das Ticket ist bereits abgeschlossen.")
            await ApplicationManager.close_application_channel(guild, channel, current, actor)
        else:
            raise ValueError("Unbekannte Aktion")
        return load_application(*key) or current


async def _refresh_control(app, channel, cfg, bot, claimed_by, message=None):
    if not message and not app.get("control_message_id"):
        return
    from .views import ApplicationChannelView
    try:
        if message is None:
            message = await channel.fetch_message(int(app["control_message_id"]))
        await message.edit(view=ApplicationChannelView(
            app_id=app["app_id"], server_id=app["server_id"],
            applicant_id=app["creator_id"], cfg=cfg, bot=bot,
            status="open", claimed_by=claimed_by,
        ))
    except Exception:
        from .manager import logger
        logger.warning("Control-Nachricht für Bewerbung %s konnte nicht aktualisiert werden.", app["app_id"])
