"""Web editor for staff-managed Discord embed messages."""
from __future__ import annotations

import asyncio
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timezone

import discord
from flask import jsonify, render_template, request, session

from bot.core.supabase_client import get_service_supabase
from bot.features.editable_messages.cog import message_payload
from bot.features.editable_messages.content import build_message


def register_editable_message_routes(app, login_required, is_mbl, get_bot, bot_get, cached_guild):
    def can_access(user, guild_id):
        from .ticket_setup_routes import _discord_admin_on_server
        from .role_access import setup_allowed
        admin = lambda u, sid: _discord_admin_on_server(u, sid, bot_get, cached_guild, is_mbl)
        return setup_allowed(user, guild_id, "editable-messages", admin, bot_get)

    @app.route("/dashboard/setup/editable-messages")
    @login_required
    def editable_messages_page():
        return render_template("setup_editable_messages.html", user=session["user"])

    @app.route("/api/setup/editable-messages/<guild_id>", methods=["GET"])
    @login_required
    def editable_messages_data(guild_id):
        if not can_access(session["user"], guild_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        bot = get_bot()
        guild = bot.get_guild(int(guild_id)) if bot and guild_id.isdigit() else None
        if guild is None:
            return jsonify({"error": "Server oder Bot nicht verfügbar"}), 503
        rows = (get_service_supabase().table("editable_messages")
                .select("id,channel_id,message_id,embed_data,updated_at")
                .eq("guild_id", guild_id).order("id").execute().data or [])
        channels = [{"id": str(c.id), "name": c.name} for c in guild.text_channels]
        return jsonify({"channels": channels, "messages": rows})

    @app.route("/api/setup/editable-messages/<guild_id>", methods=["POST"])
    @login_required
    def save_editable_message(guild_id):
        user = session["user"]
        if not can_access(user, guild_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Ungültige Nachrichtendaten."}), 400
        channel_id = str(body.get("channel_id", ""))
        record_id = body.get("id")
        if not channel_id.isdigit():
            return jsonify({"error": "Bitte einen gültigen Kanal auswählen."}), 400
        if record_id is not None:
            if isinstance(record_id, bool) or not str(record_id).isdigit() or not 0 < int(record_id) <= 9223372036854775807:
                return jsonify({"error": "Ungültige Nachrichten-ID."}), 400
            record_id = int(record_id)
        record = None
        if record_id:
            rows = (get_service_supabase().table("editable_messages")
                    .select("id,channel_id,message_id,embed_data")
                    .eq("guild_id", guild_id).eq("id", record_id).limit(1).execute().data or [])
            if not rows:
                return jsonify({"error": "Nachricht nicht gefunden."}), 404
            record = rows[0]
        # Older clients omit segments: keep existing modules instead of deleting them.
        previous_segments = (record.get("embed_data") or {}).get("segments", []) if record else []
        try:
            if record and "format" not in body:
                body["format"] = (record.get("embed_data") or {}).get("format", "embed")
            data = build_message(body, body.get("segments", previous_segments), record_id)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        bot = get_bot()
        guild = bot.get_guild(int(guild_id)) if bot and guild_id.isdigit() else None
        if not bot or not bot.is_ready() or not bot.loop.is_running() or not guild:
            return jsonify({"error": "Bot oder Server ist derzeit nicht verfügbar."}), 503
        channel = guild.get_channel(int(channel_id))
        if not isinstance(channel, discord.TextChannel):
            return jsonify({"error": "Der Zielkanal ist nicht verfügbar."}), 400

        async def send_or_edit():
            sb = get_service_supabase()
            if record_id:
                row = record
                old_channel = guild.get_channel(int(row["channel_id"]))
                if not isinstance(old_channel, discord.TextChannel):
                    raise ValueError("Bisheriger Kanal nicht verfügbar")
                old_message = await old_channel.fetch_message(int(row["message_id"]))
                if old_message.author.id != bot.user.id:
                    raise ValueError("Nachricht gehört nicht mehr dem Bot")
                if old_channel.id == channel.id:
                    message = await old_message.edit(**message_payload(data, int(record_id), editing=True))
                else:
                    message = await channel.send(**message_payload(data, int(record_id)))
                try:
                    sb.table("editable_messages").update({"channel_id": str(channel.id), "message_id": str(message.id),
                        "embed_data": data, "updated_by": str(user.get("id", "")),
                        "updated_at": datetime.now(timezone.utc).isoformat()}).eq("guild_id", guild_id).eq("id", record_id).execute()
                except Exception:
                    if old_channel.id != channel.id:
                        await message.delete()
                    raise
                if old_channel.id != channel.id:
                    await old_message.delete()
                return int(record_id)
            message = await channel.send(**message_payload(data))
            new_id = None
            try:
                result = sb.table("editable_messages").insert({"guild_id": guild_id, "channel_id": str(channel.id),
                    "message_id": str(message.id), "embed_data": data, "created_by": str(user.get("id", "")),
                    "updated_by": str(user.get("id", ""))}).execute()
                new_id = int(result.data[0]["id"])
                if data["format"] == "embed":
                    await message.edit(**message_payload(data, new_id, editing=True))
                return new_id
            except Exception:
                if new_id is not None:
                    sb.table("editable_messages").delete().eq("guild_id", guild_id).eq("id", new_id).execute()
                await message.delete()
                raise

        try:
            future = asyncio.run_coroutine_threadsafe(send_or_edit(), bot.loop)
            saved_id = future.result(timeout=90)
            return jsonify({"ok": True, "id": saved_id})
        except FutureTimeout:
            return jsonify({"error": "Die Aktion wird noch verarbeitet. Bitte lade die Seite neu."}), 503
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 404
        except discord.Forbidden:
            return jsonify({"error": "Dem Bot fehlen Rechte im Zielkanal."}), 403
        except Exception:
            app.logger.exception("Web-Embed konnte nicht gespeichert werden")
            return jsonify({"error": "Die Nachricht konnte nicht gespeichert werden."}), 500
