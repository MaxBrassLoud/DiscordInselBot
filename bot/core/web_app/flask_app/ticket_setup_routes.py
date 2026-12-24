"""
bot/core/web_app/flask_app/ticket_setup_routes.py
==================================================
Web-basiertes Ticket-System Setup & Bearbeitung.
HTML-Templates liegen in templates/ – kein hardcoded HTML mehr in dieser Datei.
"""

from __future__ import annotations

import os
import logging
from functools import wraps

from flask import jsonify, request, render_template, session

from bot.core.setup_catalog import SETUP_GROUPS

BOT_TOKEN = os.getenv("DISCORD_TOKEN", "")
MBL_ID    = os.getenv("MBL", "")

log = logging.getLogger("insel_web")


def _is_mbl_user(user: dict) -> bool:
    return bool(MBL_ID and user.get("id") == MBL_ID)


def _user_is_server_admin(user: dict, server_id: str) -> bool:
    if _is_mbl_user(user):
        return True
    server_roles = user.get("server_roles") or {}
    return server_id in server_roles


def _discord_admin_on_server(user: dict, server_id: str, bot_get_func, cached_guild_func, is_mbl_func=None) -> bool:
    """Check the user's live Discord Administrator permission for a guild."""
    if (is_mbl_func or _is_mbl_user)(user):
        return True
    uid = user.get("id", "")
    if not uid:
        return False
    try:
        if cached_guild_func(server_id) is None:
            log.debug("[setup] Bot ist nicht auf Server %s", server_id)
            return False
        member = bot_get_func(f"/guilds/{server_id}/members/{uid}")
        if not member:
            log.debug("[setup] User %s nicht auf Server %s gefunden", uid, server_id)
            return False
        guild_data = bot_get_func(f"/guilds/{server_id}")
        if isinstance(guild_data, dict) and str(guild_data.get("owner_id") or "") == str(uid):
            return True
        member_role_ids = {str(role_id) for role_id in (member.get("roles") or [])}
        guild_roles = bot_get_func(f"/guilds/{server_id}/roles")
        if not guild_roles:
            log.debug("[setup] Keine Rollen für Server %s geladen", server_id)
            return False
        for role in guild_roles:
            role_id = str(role.get("id", ""))
            if role_id == server_id or role_id in member_role_ids:
                if int(role.get("permissions", 0)) & 0x8:
                    return True
        log.debug("[setup] User %s ist kein Admin auf Server %s", uid, server_id)
        return False
    except Exception as error:
        log.error("[setup] Fehler bei Admin-Prüfung für Server %s: %s", server_id, error)
        return False


def register_ticket_setup_routes(app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url):

    def _check_server_access(user: dict, server_id: str) -> bool:
        from .role_access import setup_allowed, setup_feature_from_path, shared_setup_access
        admin = lambda u, sid: _user_is_admin_on_server(u, sid, _bot_get)
        feature = setup_feature_from_path(request.path)
        if request.path.startswith("/api/setup/guild/"):
            return shared_setup_access(user, server_id, admin, _bot_get)
        if request.path.startswith("/api/setup/status/"):
            return shared_setup_access(user, server_id, admin, _bot_get)
        return setup_allowed(user, server_id, feature, admin, _bot_get)

    def _user_is_admin_on_server(user: dict, server_id: str, bot_get_func) -> bool:
        return _discord_admin_on_server(user, server_id, bot_get_func, _cached_guild, _is_mbl)

    # ── GET /dashboard/setup ─────────────────────────────────────────────────
    @app.route("/dashboard/setup")
    @login_required
    def setup_overview():
        user = session["user"]
        return render_template("setup_overview.html", user=user, is_mbl=_is_mbl(user), setup_groups=SETUP_GROUPS)

    # ── GET /dashboard/setup/tickets ─────────────────────────────────────────
    @app.route("/dashboard/setup/tickets")
    @login_required
    def setup_tickets():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_tickets.html", user=user, server_id=server_id)

    # ── GET /dashboard/setup/welcomer ─────────────────────────────────────────
    @app.route("/dashboard/setup/welcomer")
    @login_required
    def setup_welcomer():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_welcomer.html", user=user, server_id=server_id)

    # ── GET /dashboard/setup/media ────────────────────────────────────────────
    @app.route("/dashboard/setup/media")
    @login_required
    def setup_media():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_media.html", user=user, server_id=server_id)

    # ── GET /dashboard/setup/cc-insel ────────────────────────────────────────
    @app.route("/dashboard/setup/cc-insel")
    @login_required
    def setup_cc_insel():
        user = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_cc_insel.html", user=user, server_id=server_id)

    # ── GET /api/setup/guild/<server_id>/channels ─────────────────────────────
    @app.route("/api/setup/guild/<server_id>/channels")
    @login_required
    def api_setup_channels(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        data = _bot_get(f"/guilds/{server_id}/channels")
        if data is None:
            return jsonify({"error": "Kanäle konnten nicht von Discord geladen werden."}), 502
        text_channels = [
            {"id": c["id"], "name": c["name"], "type": c["type"], "parent_id": c.get("parent_id"), "position": c.get("position", 0)}
            for c in data if c["type"] in (0, 2, 4, 5)
        ]
        return jsonify({"channels": text_channels})

    # ── GET /api/setup/guild/<server_id>/roles ────────────────────────────────
    @app.route("/api/setup/guild/<server_id>/roles")
    @login_required
    def api_setup_roles(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        data = _bot_get(f"/guilds/{server_id}/roles")
        if data is None:
            return jsonify({"error": "Rollen konnten nicht von Discord geladen werden."}), 502
        roles = [
            {"id": r["id"], "name": r["name"], "color": r.get("color", 0), "position": r.get("position", 0)}
            for r in sorted(data, key=lambda x: -x.get("position", 0))
            if r["name"] != "@everyone"
        ]
        return jsonify({"roles": roles})

    # ── GET /api/setup/tickets/<server_id> ───────────────────────────────────
    @app.route("/api/setup/tickets/<server_id>", methods=["GET"])
    @login_required
    def api_get_ticket_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            srv = sb.table("ticket_servers").select("*").eq("server_id", server_id).execute()
            config = srv.data[0] if srv.data else None
            modules = []
            if config:
                mods_raw = sb.table("ticket_modules").select("*").eq("server_id", server_id).execute().data or []
                for mod in mods_raw:
                    roles = sb.table("ticket_module_roles").select("role_id").eq("module_id", mod["id"]).execute()
                    mod["staff_role_ids"] = [r["role_id"] for r in (roles.data or [])]
                    modules.append(mod)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": config,
                "modules": modules,
                "guild": {
                    "name": guild.get("name", server_id) if guild else server_id,
                    "icon": _guild_icon_url(guild) if guild else None,
                },
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── POST /api/setup/tickets/<server_id> ──────────────────────────────────
    @app.route("/api/setup/tickets/<server_id>", methods=["POST"])
    @login_required
    def api_save_ticket_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            data = {
                "server_id":             server_id,
                "category_id":           body.get("category_id") or None,
                "panel_channel_id":      body.get("panel_channel_id") or None,
                "log_channel_id":        body.get("log_channel_id") or None,
                "staff_ping_channel_id": body.get("staff_ping_channel_id") or None,
            }
            existing = sb.table("ticket_servers").select("server_id").eq("server_id", server_id).execute()
            if existing.data:
                sb.table("ticket_servers").update(data).eq("server_id", server_id).execute()
            else:
                data["ticket_counter"] = 0
                sb.table("ticket_servers").insert(data).execute()
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── GET /api/setup/tickets/<server_id>/modules ───────────────────────────
    @app.route("/api/setup/tickets/<server_id>/modules", methods=["GET"])
    @login_required
    def api_get_modules(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb = get_supabase()
            mods = sb.table("ticket_modules").select("*").eq("server_id", server_id).execute().data or []
            for mod in mods:
                roles = sb.table("ticket_module_roles").select("role_id").eq("module_id", mod["id"]).execute()
                mod["staff_role_ids"] = [r["role_id"] for r in (roles.data or [])]
            return jsonify({"modules": mods})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── POST /api/setup/tickets/<server_id>/modules ──────────────────────────
    @app.route("/api/setup/tickets/<server_id>/modules", methods=["POST"])
    @login_required
    def api_add_module(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            srv = sb.table("ticket_servers").select("server_id").eq("server_id", server_id).execute()
            if not srv.data:
                return jsonify({"error": "Ticket-System nicht eingerichtet. Zuerst Server-Einstellungen speichern."}), 400
            result = sb.table("ticket_modules").insert({
                "server_id":      server_id,
                "name":           body.get("name", "Modul"),
                "description":    body.get("description", ""),
                "max_tickets":    int(body.get("max_tickets", 1)),
                "modal_question": body.get("modal_question", "Bitte beschreibe dein Anliegen."),
                "button_emoji":   body.get("button_emoji", "🎫"),
                "category_id":    body.get("category_id") or None,
            }).execute()
            if not result.data:
                return jsonify({"error": "Modul konnte nicht erstellt werden"}), 500
            mod_id   = result.data[0]["id"]
            role_ids = body.get("staff_role_ids", [])
            for role_id in role_ids:
                sb.table("ticket_module_roles").insert({
                    "module_id": mod_id, "role_id": str(role_id)
                }).execute()
            return jsonify({"ok": True, "module_id": mod_id})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── PUT /api/setup/tickets/<server_id>/modules/<mod_id> ──────────────────
    @app.route("/api/setup/tickets/<server_id>/modules/<int:mod_id>", methods=["PUT"])
    @login_required
    def api_update_module(server_id, mod_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            sb.table("ticket_modules").update({
                "name":           body.get("name"),
                "description":    body.get("description"),
                "max_tickets":    int(body.get("max_tickets", 1)),
                "modal_question": body.get("modal_question"),
                "button_emoji":   body.get("button_emoji", "🎫"),
                "category_id":    body.get("category_id") or None,
            }).eq("id", mod_id).eq("server_id", server_id).execute()
            sb.table("ticket_module_roles").delete().eq("module_id", mod_id).execute()
            for role_id in body.get("staff_role_ids", []):
                sb.table("ticket_module_roles").insert({
                    "module_id": mod_id, "role_id": str(role_id)
                }).execute()
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── DELETE /api/setup/tickets/<server_id>/modules/<mod_id> ───────────────
    @app.route("/api/setup/tickets/<server_id>/modules/<int:mod_id>", methods=["DELETE"])
    @login_required
    def api_delete_module(server_id, mod_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb = get_supabase()
            sb.table("ticket_module_roles").delete().eq("module_id", mod_id).execute()
            sb.table("ticket_modules").delete().eq("id", mod_id).eq("server_id", server_id).execute()
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── POST /api/setup/tickets/<server_id>/panel ─────────────────────────────
    @app.route("/api/setup/tickets/<server_id>/panel", methods=["POST"])
    @login_required
    def api_send_panel(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            import requests as req_lib
            sb = get_supabase()
            srv = sb.table("ticket_servers").select("*").eq("server_id", server_id).execute()
            if not srv.data:
                return jsonify({"error": "Ticket-System nicht konfiguriert"}), 400
            config = srv.data[0]
            panel_channel_id = config.get("panel_channel_id")
            if not panel_channel_id:
                return jsonify({"error": "Kein Panel-Channel konfiguriert"}), 400
            mods = sb.table("ticket_modules").select("*").eq("server_id", server_id).execute().data or []
            if not mods:
                return jsonify({"error": "Keine Module konfiguriert"}), 400

            body = request.get_json() or {}
            panel_title = body.get("panel_title", "🎫 Support-Tickets")
            panel_desc  = body.get("panel_desc", "Wähle ein Modul aus den Buttons unten um ein Ticket zu erstellen.")

            DISCORD_API_URL = "https://discord.com/api/v10"
            headers = {"Authorization": f"Bot {BOT_TOKEN}", "Content-Type": "application/json"}

            fields = [
                {"name": f"{m.get('button_emoji', '🎫')} {m['name']}", "value": m.get("description", "–") or "–", "inline": False}
                for m in mods
            ]
            embed = {"title": panel_title, "description": panel_desc, "color": 0x4ade80, "fields": fields}
            components = [{"type": 1, "components": [{"type": 2, "style": 1, "label": "🎫 Ticket erstellen", "custom_id": "ticket_panel_open"}]}]
            payload = {"embeds": [embed], "components": components}

            existing_msg_id = config.get("panel_message_id")
            panel_sent      = False
            new_msg_id      = existing_msg_id

            if existing_msg_id:
                edit_r = req_lib.patch(
                    f"{DISCORD_API_URL}/channels/{panel_channel_id}/messages/{existing_msg_id}",
                    headers=headers, json=payload, timeout=8,
                )
                if edit_r.status_code in (200, 204):
                    panel_sent = True
                else:
                    existing_msg_id = None

            if not panel_sent:
                send_r = req_lib.post(
                    f"{DISCORD_API_URL}/channels/{panel_channel_id}/messages",
                    headers=headers, json=payload, timeout=8,
                )
                if send_r.ok:
                    new_msg_id = send_r.json().get("id")
                    panel_sent = True
                else:
                    return jsonify({"error": f"Discord API Fehler {send_r.status_code}: {send_r.text[:300]}"}), 502

            sb.table("ticket_servers").update({
                "panel_message_id": new_msg_id,
                "panel_channel_id": panel_channel_id,
            }).eq("server_id", server_id).execute()

            return jsonify({"ok": True, "panel_sent": panel_sent, "message_id": new_msg_id})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── GET /api/setup/welcomer/<server_id> ───────────────────────────────────
    @app.route("/api/setup/welcomer/<server_id>", methods=["GET"])
    @login_required
    def api_get_welcomer_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            row = sb.table("settings").select("*").eq("guild_id", server_id).execute()
            config = row.data[0] if row.data else None
            guild  = _cached_guild(server_id)
            return jsonify({
                "config": config,
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── POST /api/setup/welcomer/<server_id> ──────────────────────────────────
    @app.route("/api/setup/welcomer/<server_id>", methods=["POST"])
    @login_required
    def api_save_welcomer_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            data = {
                "guild_id":           server_id,
                "welcome_channel_id": body.get("welcome_channel_id") or None,
                "goodbye_channel_id": body.get("goodbye_channel_id") or None,
                "welcome_enabled":    bool(body.get("welcome_enabled", True)),
                "goodbye_enabled":    bool(body.get("goodbye_enabled", True)),
            }
            from bot.core.settings import invalidate_settings
            existing = sb.table("settings").select("id").eq("guild_id", server_id).execute()
            if existing.data:
                sb.table("settings").update(data).eq("guild_id", server_id).execute()
            else:
                from bot.core.settings import build_settings_insert
                sb.table("settings").insert(build_settings_insert(server_id, data)).execute()
            invalidate_settings(server_id)
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── GET /api/setup/media/<server_id> ──────────────────────────────────────
    @app.route("/api/setup/media/<server_id>", methods=["GET"])
    @login_required
    def api_get_media_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            row = sb.table("settings").select("*").eq("guild_id", server_id).execute()
            config = row.data[0] if row.data else None
            guild  = _cached_guild(server_id)
            return jsonify({
                "config": config,
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── POST /api/setup/media/<server_id> ─────────────────────────────────────
    @app.route("/api/setup/media/<server_id>", methods=["POST"])
    @login_required
    def api_save_media_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            data = {
                "guild_id":         server_id,
                "image_channel_id": body.get("image_channel_id") or None,
                "forward_images":   bool(body.get("forward_images", True)),
                "forward_videos":   bool(body.get("forward_videos", True)),
                "forward_youtube":  bool(body.get("forward_youtube", True)),
                "forward_twitch":   bool(body.get("forward_twitch", True)),
            }
            from bot.core.settings import invalidate_settings
            existing = sb.table("settings").select("id").eq("guild_id", server_id).execute()
            if existing.data:
                sb.table("settings").update(data).eq("guild_id", server_id).execute()
            else:
                from bot.core.settings import build_settings_insert
                sb.table("settings").insert(build_settings_insert(server_id, data)).execute()
            invalidate_settings(server_id)
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── GET/POST /api/setup/cc-insel/<server_id> ────────────────────────────
    @app.route("/api/setup/cc-insel/<server_id>", methods=["GET"])
    @login_required
    def api_get_cc_insel_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            row = (get_supabase().table("cc_insel_bridge_config").select("*")
                   .eq("server_id", server_id).limit(1).execute())
            config = row.data[0] if row.data else None
            if config:
                config = dict(config)
                config["secret_set"] = bool(config.pop("signing_secret", ""))
            guild = _cached_guild(server_id)
            return jsonify({
                "config": config,
                "guild": {"name": guild.get("name", server_id) if guild else server_id,
                          "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/cc-insel/<server_id>", methods=["POST"])
    @login_required
    def api_save_cc_insel_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from urllib.parse import urlparse
            from bot.core.supabase_client import get_service_supabase as get_supabase
            body = request.get_json() or {}
            endpoint = str(body.get("endpoint_url") or "").strip().rstrip("/")
            parsed = urlparse(endpoint)
            if parsed.scheme != "https" or not parsed.netloc:
                return jsonify({"error": "Die Schnittstellenadresse muss eine gültige HTTPS-Adresse sein."}), 400

            sb = get_supabase()
            existing = (sb.table("cc_insel_bridge_config").select("signing_secret")
                        .eq("server_id", server_id).limit(1).execute())
            old_secret = existing.data[0].get("signing_secret", "") if existing.data else ""
            entered_secret = str(body.get("signing_secret") or "")
            secret = entered_secret if entered_secret.strip() else old_secret
            ticket_enabled = bool(body.get("ticket_enabled", False))
            if ticket_enabled and not secret:
                return jsonify({"error": "Für Ticket-Meldungen musst du zuerst das gemeinsame Geheimnis hinterlegen."}), 400
            data = {
                "server_id": server_id,
                "ticket_enabled": ticket_enabled,
                "test_mode": bool(body.get("test_mode", False)),
                "endpoint_url": endpoint,
                "signing_secret": secret,
                "card_code": str(body.get("card_code") or "s26").strip()[:40],
                "service_name": str(body.get("service_name") or "Inselbot").strip()[:40],
            }
            if len(data["card_code"]) < 1 or len(data["service_name"]) < 1:
                return jsonify({"error": "Kartenkennung und Dienstname dürfen nicht leer sein."}), 400
            if existing.data:
                sb.table("cc_insel_bridge_config").update(data).eq("server_id", server_id).execute()
            else:
                sb.table("cc_insel_bridge_config").insert(data).execute()
            return jsonify({"ok": True, "secret_set": bool(secret)})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ── GET /api/setup/servers ────────────────────────────────────────────────
    @app.route("/api/setup/servers")
    @login_required
    def api_setup_servers():
        from .role_access import allowed_setup_features
        user         = session["user"]
        server_roles = user.get("server_roles") or {}

        if _is_mbl(user):
            all_ids = _get_all_known_server_ids()
        else:
            all_ids = list(server_roles.keys())

        servers = []
        skipped = 0
        for sid in all_ids:
            features = allowed_setup_features(
                user, sid, lambda u, s: _user_is_admin_on_server(u, s, _bot_get), _bot_get
            )
            if not features:
                continue
            guild = _cached_guild(sid)
            if guild is None:
                # Bot ist nicht auf diesem Server – überspringen
                skipped += 1
                log.debug(f"[setup] Überspringe Server {sid} – Bot nicht vorhanden")
                continue
            servers.append({
                "server_id": sid,
                "name":      guild.get("name", sid) if guild else sid,
                "icon":      _guild_icon_url(guild) if guild else None,
                "features": sorted(features),
            })

        if skipped > 0:
            log.info(f"[setup] {skipped} Server übersprungen (Bot nicht vorhanden)")

        return jsonify({"servers": servers})

    # ── GET /api/setup/status/<server_id> ────────────────────────────────────
    @app.route("/api/setup/status/<server_id>")
    @login_required
    def api_setup_status(server_id):
        """Return a small, failure-tolerant setup summary for the overview.

        The individual setup pages remain the source of truth.  This endpoint is
        deliberately best-effort so an optional feature or a migration that has
        not run yet never prevents admins from opening the setup screen.
        """
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403

        try:
            # Setup authorization is checked against Discord Administrator
            # permissions above; keep table access on the backend role.
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()

            def first(table: str, key: str = "guild_id", columns: str = "*") -> dict | None:
                try:
                    result = sb.table(table).select(columns).eq(key, server_id).limit(1).execute()
                    return result.data[0] if result.data else {}
                except Exception:
                    log.warning("Setup-Status für %s nicht verfügbar", table)
                    return None

            def configured(row, *fields):
                if row is None:
                    return None
                return any(row.get(field) for field in fields) if fields else bool(row)

            settings = first("settings")
            tickets = first("ticket_servers", "server_id")
            applications = first("application_servers", "server_id")
            admin_roles = [configured(row, "web_admin_role_ids") for row in (tickets, applications)]
            statuses = {
                "role-permissions": configured(first("guild_role_permissions")),
                "tickets": configured(tickets, "panel_channel_id"),
                "applications": configured(applications, "panel_channel_id"),
                "welcomer": configured(settings, "welcome_channel_id", "goodbye_channel_id"),
                "media": configured(settings, "image_channel_id"),
                "voice": configured(first("voice_creator_config", "server_id"), "channel_id"),
                "moderation": configured(settings, "moderation_log_channel_id"),
                "linkprotection": configured(
                    first("link_protection_config", "server_id"),
                    "enabled", "moderation_log_channel_id",
                ),
                "wordfilter": configured(
                    first("word_filter_config", "server_id"), "enabled", "log_channel_id"
                ),
                "spieleabend": configured(settings, "channel_id", "ping_role_id"),
                "events": configured(settings, "event_channel_id"),
                "rollen": configured(first("role_modules", columns="role_id")),
                "level": configured(settings, "level_channel_id"),
                "streamnotifications": configured(first("stream_notifications_config")),
                "geburtstage": configured(settings, "birthday_channel_id"),
                "webdashboard": True if any(admin_roles) else (None if None in admin_roles else False),
                "cc-insel": configured(first("cc_insel_bridge_config", "server_id", "endpoint_url")),
                "cc-announcements": configured(first("cc_announcement_config", "server_id", "server_id")),
            }
            from .role_access import allowed_setup_features
            features = allowed_setup_features(
                user, server_id, lambda u, s: _user_is_admin_on_server(u, s, _bot_get), _bot_get
            )
            return jsonify({"statuses": {key: value for key, value in statuses.items() if key in features}})
        except Exception as e:
            log.warning(f"[setup] Status konnte nicht geladen werden: {e}")
            return jsonify({"statuses": {}})


def _get_all_known_server_ids():
    try:
        from bot.core.supabase_client import get_service_supabase as get_supabase
        sb  = get_supabase()
        ids = set()

        # 1. Prefer discord.py's gateway cache.  `/users/@me/guilds` is an
        # OAuth-user endpoint and is not reliable as the sole source for a bot
        # token, which previously made servers disappear from the setup page.
        bot_guild_ids = set()
        try:
            from .app import get_bot_instance
            bot = get_bot_instance()
            for guild in (getattr(bot, "guilds", ()) if bot else ()):
                guild_id = str(getattr(guild, "id", "") or "")
                if guild_id:
                    bot_guild_ids.add(guild_id)
                    ids.add(guild_id)
        except Exception as exc:
            log.debug(f"[setup] Gateway-Guilds nicht verfügbar: {exc}")

        # 2. REST fallback only before the gateway has supplied guilds.  The
        # dashboard's normal bot process already has this data in memory.
        if not bot_guild_ids and BOT_TOKEN:
            try:
                import requests as req_lib
                r = req_lib.get(
                    "https://discord.com/api/v10/users/@me/guilds",
                    headers={"Authorization": f"Bot {BOT_TOKEN}"},
                    timeout=5,
                )
                if r.ok:
                    guilds = r.json()
                    if isinstance(guilds, list):
                        for g in guilds:
                            gid = g.get("id")
                            if gid:
                                bot_guild_ids.add(gid)
                                ids.add(gid)
                        log.info(f"[setup] Bot ist auf {len(bot_guild_ids)} Guilds (Gateway/Discord API)")
                else:
                    log.warning(f"[setup] Bot-Guilds API fehlgeschlagen: {r.status_code}")
            except Exception as e:
                log.error(f"[setup] Bot-Guilds laden fehlgeschlagen: {e}")

        # 3. DB-Tabellen durchsuchen
        server_id_tables = [
            "ticket_servers", "application_servers",
            "voice_creator_config", "raid_ignored_roles",
            "birthdays", "minecraft_names", "votings",
        ]
        guild_id_tables = [
            "settings", "stream_notifications_config", "role_modules",
        ]
        db_ids = set()
        for table in server_id_tables:
            try:
                for row in (sb.table(table).select("server_id").execute().data or []):
                    sid = row.get("server_id")
                    if sid:
                        db_ids.add(sid)
            except Exception:
                pass
        for table in guild_id_tables:
            try:
                for row in (sb.table(table).select("guild_id").execute().data or []):
                    gid = row.get("guild_id")
                    if gid:
                        db_ids.add(gid)
            except Exception:
                pass

        # Nur Server hinzufügen die der Bot kennt (oder alle für MBL)
        ids.update(db_ids)
        return sorted(ids)
    except Exception:
        return []
