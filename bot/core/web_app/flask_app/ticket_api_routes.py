"""API für die Verwaltung von Bewerbungstickets."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone

from flask import g, jsonify, request

from bot.core.supabase_client import get_service_supabase
from bot.features.applications.actions import (
    ApiActor, TicketActionError, perform_action, ticket_actor, ticket_status,
)
from bot.features.applications.manager import ApplicationManager

log = logging.getLogger("open_api.tickets")
log.setLevel(logging.INFO)


class _RedactOpenApiAccessLog(logging.Filter):
    """Werkzeug schreibt sonst auch den alten api_key-Queryparameter ins Log."""
    def filter(self, record):
        message = record.getMessage()
        if "/open-api/" in message:
            message = re.sub(r"(/open-api/[^\s?\"']*)\?[^\s\"']*", r"\1", message)
            message = re.sub(r"insel_[A-Za-z0-9_-]+", "[redacted]", message)
            record.msg, record.args = message, ()
        return True


TICKET_ENDPOINTS = [
    ("status", "GET", "", "tickets.read", "Bewerbungsstatus abrufen"),
    ("uebernehmen", "POST", "/uebernehmen", "tickets.write", "Bewerbung übernehmen"),
    ("annehmen", "POST", "/annehmen", "tickets.write", "Bewerbung annehmen"),
    ("ablehnen", "POST", "/ablehnen", "tickets.write", "Bewerbung ablehnen"),
    ("schliessen", "POST", "/schliessen", "tickets.write", "Ticket schließen und Transkript sichern"),
]


def endpoint_descriptions():
    return [{
        "id": f"tickets.{action}", "label": description, "method": method,
        "path": f"/open-api/tickets/{{kanal}}{suffix}", "scope": scope,
        "description": description, "tags": ["tickets"],
        "params": [{"name": "guild_id", "required": False, "type": "snowflake",
                    "description": "Server-ID bei nicht servergebundenem Schlüssel"}],
        "placeholders": [{"name": "kanal", "type": "snowflake", "required": True}],
        **({"body": {"bearbeiter": "Milo", **({"grund": "Begründung"} if action == "ablehnen" else {})}}
           if method == "POST" else {}),
    } for action, method, suffix, scope, description in TICKET_ENDPOINTS]


def error_response(code, message, status):
    return jsonify({"ok": False, "fehler": code, "text": message}), status


def _lookup_ticket(channel_id: str, key: dict):
    if not re.fullmatch(r"[0-9]{1,20}", channel_id):
        return None, error_response("ticket_unbekannt", "Ticket unbekannt.", 404)
    requested = request.args.get("guild_id")
    bound = str(key.get("guild_id") or "")
    if requested and not re.fullmatch(r"[0-9]{1,20}", requested):
        return None, error_response("ungueltiger_server", "Ungültige Server-ID.", 400)
    if bound and requested and bound != requested:
        return None, error_response("keine_berechtigung", "Keine Serverberechtigung.", 403)
    if not bound and not requested:
        return None, error_response("server_fehlt", "guild_id ist für diesen Schlüssel erforderlich.", 400)
    rows = get_service_supabase().table("applications").select("*").eq(
        "channel_id", channel_id
    ).limit(2).execute().data or []
    if not rows or rows[0].get("imported"):
        return None, error_response("ticket_unbekannt", "Ticket unbekannt.", 404)
    if len(rows) != 1:
        return None, error_response("mehrdeutiges_ticket", "Ticket ist nicht eindeutig.", 409)
    if str(rows[0]["server_id"]) != (bound or requested):
        return None, error_response("keine_berechtigung", "Keine Serverberechtigung.", 403)
    return rows[0], None


def _body(action):
    data = request.get_json(silent=True) if request.is_json else None
    allowed = {"bearbeiter", "grund"} if action == "ablehnen" else {"bearbeiter"}
    if not isinstance(data, dict) or set(data) - allowed:
        return None
    name = data.get("bearbeiter")
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not re.fullmatch(r"[\w .-]{1,64}", name) or "insel_" in name.lower():
        return None
    reason = data.get("grund")
    if action == "ablehnen" and (not isinstance(reason, str) or not reason.strip() or len(reason) > 500):
        return None
    return name, reason.strip() if reason else None


def _unix_time(app):
    raw = app.get("updated_at") or app.get("closed_at") or app.get("created_at")
    if not raw:
        return None
    stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return int(stamp.timestamp())


async def _run_action(bot, app, action, name, reason):
    guild = bot.get_guild(int(app["server_id"]))
    channel = guild.get_channel(int(app["channel_id"])) if guild else None
    # Nur der in der Bewerbung gespeicherte Textkanal ist zulässig.
    import discord
    if not guild or not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
        raise RuntimeError("Bewerbungskanal nicht verfügbar")
    cfg = await ApplicationManager.get_server_config(str(guild.id))
    if not cfg:
        raise RuntimeError("Bewerbungskonfiguration fehlt")
    return await perform_action(action=action, app=app, guild=guild, channel=channel,
                                actor=ApiActor(name), cfg=cfg, bot=bot, reason=reason)


def register_ticket_routes(app, require_api_key, get_bot):
    access_log = logging.getLogger("werkzeug")
    if not any(isinstance(item, _RedactOpenApiAccessLog) for item in access_log.filters):
        access_log.addFilter(_RedactOpenApiAccessLog())

    @app.after_request
    def audit_ticket_request(response):
        if request.path.startswith("/open-api/tickets/"):
            channel = (request.view_args or {}).get("kanal", "")
            log.info("Ticket-API %s", json.dumps({
                "zeitpunkt": datetime.now(timezone.utc).isoformat(),
                "ticket": channel if re.fullmatch(r"[0-9]{1,20}", channel) else None,
                "aktion": getattr(g, "ticket_action", (request.endpoint or "").removeprefix("ticket_api_") or request.method),
                "bearbeiter": getattr(g, "ticket_actor", None),
                "http": response.status_code,
            }, ensure_ascii=False))
        return response

    def handle(kanal, action):
        g.ticket_action = action
        parsed = None
        if action != "status":
            parsed = _body(action)
            if parsed is None:
                return error_response("ungueltiger_body", "Bearbeiter und bei Ablehnung ein Grund sind erforderlich.", 400)
            g.ticket_actor = parsed[0]
        try:
            ticket, err = _lookup_ticket(kanal, request.api_key_data)
            if err:
                return err
            bot = get_bot()
            guild = bot.get_guild(int(ticket["server_id"])) if bot and bot.is_ready() else None
            if action == "status":
                name = ticket_actor(ticket, guild)
                g.ticket_actor = name if name and "insel_" not in name.lower() else None
                return jsonify({"ok": True, "status": ticket_status(ticket), "bearbeiter": name,
                                "bewerber_id": str(ticket["creator_id"]),
                                "minecraft_name": ticket.get("minecraft_name"),
                                "geaendert": _unix_time(ticket)})
            status = ticket_status(ticket)
            if action == "uebernehmen" and status != "offen":
                if status == "uebernommen":
                    return error_response("schon_uebernommen", "Die Bewerbung wurde bereits übernommen.", 409)
                return error_response("ungueltiger_status", "Die Bewerbung ist nicht mehr offen.", 409)
            if action in ("annehmen", "ablehnen") and status not in ("offen", "uebernommen"):
                return error_response("ungueltiger_status", "Die Bewerbung ist nicht mehr offen.", 409)
            if status == "geschlossen" or (
                status == "abgelehnt" and
                (action != "schliessen" or ticket.get("channel_closed_at"))
            ):
                return error_response("ungueltiger_status", "Das Ticket ist bereits abgeschlossen.", 409)
            if not bot or not bot.is_ready() or not bot.loop.is_running():
                return error_response("bot_nicht_verfuegbar", "Der Bot ist derzeit nicht verfügbar.", 503)
            future = asyncio.run_coroutine_threadsafe(
                _run_action(bot, ticket, action, parsed[0], parsed[1]), bot.loop
            )
            result = future.result(timeout=90)
            return jsonify({"ok": True, "status": ticket_status(result),
                            "bearbeiter": parsed[0]})
        except TicketActionError as exc:
            return error_response(exc.code, str(exc), 400 if exc.code == "grund_fehlt" else 409)
        except FutureTimeout:
            log.warning("Ticket-Aktion %s für Kanal %s läuft noch.", action, kanal)
            return error_response("bot_nicht_verfuegbar", "Die Aktion wird noch verarbeitet. Status prüfen.", 503)
        except Exception as exc:
            log.error("Ticket-Aktion %s für Kanal %s fehlgeschlagen (%s).", action, kanal, type(exc).__name__)
            return error_response("bot_nicht_verfuegbar", "Die Aktion ist derzeit nicht verfügbar.", 503)

    def make_view(action):
        def view(kanal):
            return handle(kanal, action)
        return view

    for action, method, suffix, scope, _ in TICKET_ENDPOINTS:
        app.add_url_rule(f"/open-api/tickets/<kanal>{suffix}", endpoint=f"ticket_api_{action}",
                         view_func=require_api_key(scope)(make_view(action)), methods=[method])
