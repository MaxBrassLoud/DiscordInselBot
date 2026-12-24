"""
bot/core/web_app/flask_app/feature_setup_routes.py
====================================================
Web-Setup Routen für alle restlichen Bot-Features:
Moderation, Linkschutz, Wortfilter, Spieleabende, Events, Rollen, Level,
Stream-Notifications, Geburtstage, Web-Dashboard.
"""

from __future__ import annotations

import os
import re
from functools import wraps

from flask import jsonify, request, render_template, session

BOT_TOKEN = os.getenv("DISCORD_TOKEN", "")
MBL_ID    = os.getenv("MBL", "")


def _is_mbl_user(user: dict) -> bool:
    return bool(MBL_ID and user.get("id") == MBL_ID)


def register_feature_setup_routes(app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url):

    def _check_server_access(user: dict, server_id: str) -> bool:
        from .ticket_setup_routes import _discord_admin_on_server
        from .role_access import setup_allowed, setup_feature_from_path
        admin = lambda u, sid: _discord_admin_on_server(u, sid, _bot_get, _cached_guild, _is_mbl)
        return setup_allowed(user, server_id, setup_feature_from_path(request.path), admin, _bot_get)

    def _get_settings(sb, guild_id: str) -> dict:
        row = sb.table("settings").select("*").eq("guild_id", guild_id).execute()
        return row.data[0] if row.data else {}

    def _upsert_settings(sb, guild_id: str, data: dict):
        from bot.core.settings import build_settings_insert, invalidate_settings
        existing = sb.table("settings").select("id").eq("guild_id", guild_id).execute()
        if existing.data:
            sb.table("settings").update(data).eq("guild_id", guild_id).execute()
        else:
            sb.table("settings").insert(build_settings_insert(guild_id, data)).execute()
        invalidate_settings(guild_id)

    @app.route("/dashboard/setup/linkprotection")
    @login_required
    def setup_linkprotection():
        user = session["user"]
        server_id = request.args.get("server_id", "")
        if not server_id or not _check_server_access(user, server_id):
            return render_template("error.html", code=403, title="Kein Zugriff",
                                   icon="🚫", msg="Du hast keine Berechtigung."), 403
        return render_template("setup_linkprotection.html", user=user, server_id=server_id)

    @app.route("/api/setup/linkprotection/<server_id>", methods=["GET"])
    @login_required
    def api_get_linkprotection(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            result = sb.table("link_protection_config").select("*").eq(
                "server_id", server_id
            ).limit(1).execute()
            allowed = sb.table("link_protection_allowed").select("id,url,channel_id,user_id,created_by,created_at").eq("server_id", server_id).order("created_at", desc=True).execute().data or []
            platforms = sb.table("link_protection_platform_whitelist").select("id,platform,channel_id,created_at").eq("server_id", server_id).order("created_at", desc=True).execute().data or []
            user_allows = sb.table("link_protection_user_allow").select("user_id,allowed_until,created_at").eq("server_id", server_id).order("created_at", desc=True).execute().data or []
            allowed_roles = sb.table("link_protection_role_allow").select("role_id,created_at").eq("server_id", server_id).order("created_at", desc=True).execute().data or []
            from bot.core.link_protection_storage import is_missing_exact_table
            exact_available = True
            try:
                exact = sb.table("link_protection_exact_allow").select("url,user_id,created_at").eq("server_id", server_id).order("created_at", desc=True).execute().data or []
            except Exception as error:
                if not is_missing_exact_table(error):
                    raise
                exact, exact_available = [], False
            guild = _cached_guild(server_id)
            return jsonify({
                "exact_links": exact,
                "exact_links_available": exact_available,
                "config": result.data[0] if result.data else {},
                "allowed_links": allowed,
                "platform_channels": platforms,
                "allowed_users": user_allows,
                "allowed_roles": allowed_roles,
                "guild": {"name": guild.get("name", server_id) if guild else server_id},
            })
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>", methods=["POST"])
    @login_required
    def api_save_linkprotection(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json() or {}
        channel_ids = body.get("allowed_channel_ids", [])
        if not isinstance(channel_ids, list) or len(channel_ids) > 5:
            return jsonify({"error": "Wähle höchstens fünf Ausnahmekanäle."}), 400
        log_channel_id = str(body.get("moderation_log_channel_id") or "")
        if body.get("enabled") and not log_channel_id:
            return jsonify({"error": "Wähle vor dem Aktivieren einen Log-Kanal."}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            data = {
                "server_id": server_id,
                "enabled": bool(body.get("enabled")),
                "moderation_log_channel_id": log_channel_id or None,
                "allowed_channel_ids": ",".join(str(value) for value in channel_ids),
            }
            existing = sb.table("link_protection_config").select("server_id").eq(
                "server_id", server_id
            ).limit(1).execute()
            if existing.data:
                sb.table("link_protection_config").update(data).eq("server_id", server_id).execute()
            else:
                sb.table("link_protection_config").insert(data).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-links", methods=["POST"])
    @login_required
    def api_add_linkprotection_allowed_link(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json() or {}
        raw_url = str(body.get("url") or "").strip()
        try:
            from bot.features.moderation.link_protection import _normalise_url
            host, path = _normalise_url(raw_url)
            if not host:
                return jsonify({"error": "Gib eine gültige Domain oder URL ein."}), 400
            channel_id = str(body.get("channel_id") or "").strip() or None
            user_id = str(body.get("user_id") or "").strip() or None
            if channel_id and not channel_id.isdigit():
                return jsonify({"error": "Der Kanal ist ungültig."}), 400
            if user_id and not re.fullmatch(r"\d{17,20}", user_id):
                return jsonify({"error": "Die Discord-ID muss 17 bis 20 Ziffern enthalten."}), 400
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            sb.table("link_protection_allowed").insert({
                "server_id": server_id, "url": f"{host}{path}", "channel_id": channel_id,
                "user_id": user_id, "created_by": str(session["user"].get("id", "web")),
            }).execute()
            return jsonify({"ok": True})
        except Exception as error:
            message = str(error)
            if "duplicate" in message.lower() or "unique" in message.lower():
                return jsonify({"error": "Diese Domain oder URL ist bereits freigegeben."}), 409
            return jsonify({"error": message}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-links/<int:entry_id>", methods=["DELETE"])
    @login_required
    def api_delete_linkprotection_allowed_link(server_id, entry_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_allowed").delete().eq("server_id", server_id).eq("id", entry_id).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/exact-links", methods=["POST", "DELETE"])
    @login_required
    def api_linkprotection_exact_links(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json() or {}
        from bot.features.moderation.link_protection import _exact_url, _allow_exact_link
        url = _exact_url(str(body.get("url") or ""))
        user_id = str(body.get("user_id") or "").strip()
        if not url or len(url) > 1800 or (user_id and not re.fullmatch(r"\d{17,20}", user_id)):
            return jsonify({"error": "Ungültiger Link oder ungültige Mitglieds-ID."}), 400
        try:
            if request.method == "POST":
                from bot.core.supabase_client import get_service_supabase
                _allow_exact_link(server_id, user_id, url, str(session["user"].get("id", "web")), get_service_supabase())
            else:
                from bot.core.supabase_client import get_service_supabase
                get_service_supabase().table("link_protection_exact_allow").delete().eq("server_id", server_id).eq("user_id", user_id).eq("url", url).execute()
            return jsonify({"ok": True})
        except Exception as error:
            from bot.core.link_protection_storage import is_missing_exact_table
            if is_missing_exact_table(error):
                return jsonify({"error": "Bitte zuerst sql/link_protection_exact_allow.sql in Supabase ausführen."}), 503
            return jsonify({"error": "Freigabe konnte nicht gespeichert werden."}), 500

    @app.route("/api/setup/linkprotection/<server_id>/platform-channels", methods=["POST"])
    @login_required
    def api_add_linkprotection_platform_channel(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json() or {}
        platform = str(body.get("platform") or "").lower()
        value = str(body.get("channel_id") or "").strip()
        if platform not in {"youtube", "twitch"} or not value:
            return jsonify({"error": "Wähle YouTube oder Twitch und gib einen Kanal an."}), 400
        try:
            from bot.features.moderation.link_protection import _extract_twitch_channel, _extract_youtube_channel, _normalise_platform_channel
            if "//" in value:
                channel_id = (_extract_youtube_channel(value) if platform == "youtube" else _extract_twitch_channel(value))
            else:
                channel_id = _normalise_platform_channel(platform, value)
            if not channel_id or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", channel_id):
                return jsonify({"error": "Der Kanalname, Handle oder Link ist ungültig."}), 400
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_platform_whitelist").insert({"server_id": server_id, "platform": platform, "channel_id": channel_id}).execute()
            return jsonify({"ok": True})
        except Exception as error:
            message = str(error)
            if "duplicate" in message.lower() or "unique" in message.lower():
                return jsonify({"error": "Dieser Kanal ist bereits freigegeben."}), 409
            return jsonify({"error": message}), 500

    @app.route("/api/setup/linkprotection/<server_id>/platform-channels/<int:entry_id>", methods=["DELETE"])
    @login_required
    def api_delete_linkprotection_platform_channel(server_id, entry_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_platform_whitelist").delete().eq("server_id", server_id).eq("id", entry_id).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-users", methods=["POST"])
    @login_required
    def api_add_linkprotection_allowed_user(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        user_id = str((request.get_json() or {}).get("user_id") or "").strip()
        if not re.fullmatch(r"\d{17,20}", user_id):
            return jsonify({"error": "Die Discord-ID muss 17 bis 20 Ziffern enthalten."}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            existing = sb.table("link_protection_user_allow").select("user_id").eq("server_id", server_id).eq("user_id", user_id).limit(1).execute()
            data = {"server_id": server_id, "user_id": user_id, "allowed_until": None}
            if existing.data:
                sb.table("link_protection_user_allow").update(data).eq("server_id", server_id).eq("user_id", user_id).execute()
            else:
                sb.table("link_protection_user_allow").insert(data).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-users/<user_id>", methods=["DELETE"])
    @login_required
    def api_delete_linkprotection_allowed_user(server_id, user_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        if not re.fullmatch(r"\d{17,20}", user_id):
            return jsonify({"error": "Ungültige Discord-ID."}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_user_allow").delete().eq("server_id", server_id).eq("user_id", user_id).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-roles", methods=["POST"])
    @login_required
    def api_add_linkprotection_allowed_role(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        role_id = str((request.get_json() or {}).get("role_id") or "").strip()
        if not re.fullmatch(r"\d{17,20}", role_id):
            return jsonify({"error": "Wähle eine gültige Rolle aus."}), 400
        try:
            roles = _bot_get(f"/guilds/{server_id}/roles")
            if not isinstance(roles, list) or not any(
                str(role.get("id")) == role_id and role.get("name") != "@everyone"
                for role in roles
            ):
                return jsonify({"error": "Diese Rolle gehört nicht zu diesem Server."}), 400
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_role_allow").upsert(
                {"server_id": server_id, "role_id": role_id}, on_conflict="server_id,role_id"
            ).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/linkprotection/<server_id>/allowed-roles/<role_id>", methods=["DELETE"])
    @login_required
    def api_delete_linkprotection_allowed_role(server_id, role_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        if not re.fullmatch(r"\d{17,20}", role_id):
            return jsonify({"error": "Ungültige Rollen-ID."}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            get_service_supabase().table("link_protection_role_allow").delete().eq(
                "server_id", server_id
            ).eq("role_id", role_id).execute()
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/dashboard/setup/wordfilter")
    @login_required
    def setup_wordfilter():
        user = session["user"]
        server_id = request.args.get("server_id", "")
        if not server_id or not _check_server_access(user, server_id):
            return render_template("error.html", code=403, title="Kein Zugriff",
                                   icon="🚫", msg="Du hast keine Berechtigung."), 403
        return render_template("setup_wordfilter.html", user=user, server_id=server_id)

    @app.route("/api/setup/wordfilter/<server_id>", methods=["GET"])
    @login_required
    def api_get_wordfilter(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase
            from bot.features.moderation.raid.word_store import DEFAULT_CONFIG
            sb = get_service_supabase()
            result = sb.table("word_filter_config").select("*").eq(
                "server_id", server_id
            ).limit(1).execute()
            config = dict(DEFAULT_CONFIG)
            if result.data:
                config.update({key: value for key, value in result.data[0].items() if key in config})
            channels_data = _bot_get(f"/guilds/{server_id}/channels")
            roles_data = _bot_get(f"/guilds/{server_id}/roles")
            if not isinstance(channels_data, list) or not isinstance(roles_data, list):
                return jsonify({"error": "Discord-Kanäle oder Rollen konnten nicht geladen werden."}), 502
            roles = [
                {"id": role["id"], "name": role["name"], "color": role.get("color", 0), "position": role.get("position", 0)}
                for role in sorted(roles_data, key=lambda row: -row.get("position", 0))
                if role.get("name") != "@everyone"
            ]
            categories = {
                str(channel.get("id")): channel.get("name", "Kategorie")
                for channel in channels_data if channel.get("type") == 4
            }
            channels = [
                {
                    "id": channel["id"],
                    "name": channel["name"],
                    "type": channel["type"],
                    "position": channel.get("position", 0),
                    "parent_id": channel.get("parent_id"),
                    "category_name": categories.get(str(channel.get("parent_id")), "Ohne Kategorie"),
                }
                for channel in channels_data
                if channel.get("type") in (0, 5, 10, 11, 12)
            ]
            channels.sort(key=lambda channel: (
                str(channel.get("category_name") or "").casefold(),
                int(channel.get("position") or 0),
                str(channel.get("name") or "").casefold(),
            ))
            entries = sb.table("word_filter_entries").select(
                "id,pattern,match_type,action,severity,fuzzy,bypass_urls,bypass_code,note,enabled,hit_count,created_at,updated_at"
            ).eq("server_id", server_id).order("id").execute().data or []
            guild = _cached_guild(server_id)
            return jsonify({
                "config": config,
                "channels": channels,
                "roles": roles,
                "entries": entries,
                "guild": {"name": guild.get("name", server_id) if guild else server_id},
            })
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/wordfilter/<server_id>", methods=["POST"])
    @login_required
    def api_save_wordfilter(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "Die Eingaben sind ungültig."}), 400
        from bot.features.moderation.raid.word_store import ACTIONS, DEFAULT_CONFIG
        action = body.get("default_action", DEFAULT_CONFIG["default_action"])
        try:
            timeout = int(body.get("timeout_minutes", DEFAULT_CONFIG["timeout_minutes"]))
        except (TypeError, ValueError):
            return jsonify({"error": "Die Timeout-Dauer muss eine ganze Zahl sein."}), 400
        if action not in ACTIONS:
            return jsonify({"error": "Ungültige Standard-Aktion."}), 400
        if not 1 <= timeout <= 40320:
            return jsonify({"error": "Die Timeout-Dauer muss zwischen 1 und 40320 Minuten liegen."}), 400
        log_channel_id = str(body.get("log_channel_id") or "")
        if log_channel_id and not re.fullmatch(r"\d{17,20}", log_channel_id):
            return jsonify({"error": "Der Meldekanal ist ungültig."}), 400
        if body.get("enabled") and not log_channel_id:
            return jsonify({"error": "Wähle vor dem Aktivieren einen Log-Kanal."}), 400
        fields = {}
        for key in ("exempt_channel_ids", "exempt_role_ids"):
            values = body.get(key, [])
            if not isinstance(values, list) or len(values) > 10:
                return jsonify({"error": "Wähle höchstens zehn Ausnahmen pro Bereich."}), 400
            if any(not re.fullmatch(r"\d{17,20}", str(value)) for value in values):
                return jsonify({"error": "Eine Kanal- oder Rollen-Ausnahme ist ungültig."}), 400
            fields[key] = ",".join(str(value) for value in values)
        fields.update({
            "enabled": bool(body.get("enabled")),
            "dry_run": bool(body.get("dry_run")),
            "default_action": action,
            "timeout_minutes": timeout,
            "log_channel_id": log_channel_id or None,
            "check_edits": bool(body.get("check_edits")),
            "delete_message": bool(body.get("delete_message")),
            "notify_user": bool(body.get("notify_user")),
        })
        try:
            from bot.core.supabase_client import get_service_supabase
            from bot.features.moderation.raid import word_store
            if not word_store.set_config(server_id, fields, client=get_service_supabase()):
                raise RuntimeError("Die Einstellungen konnten nicht gespeichert werden.")
            from .app import get_bot_instance
            bot = get_bot_instance()
            cog = bot.get_cog("WordFilterCog") if bot else None
            if cog:
                cog.invalidate(int(server_id))
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/wordfilter/<server_id>/entries", methods=["POST"])
    @login_required
    def api_add_wordfilter_entry(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "Die Eingaben sind ungültig."}), 400
        pattern = str(body.get("pattern") or "").strip()
        match_type = str(body.get("match_type") or "word").strip()
        action = str(body.get("action") or "").strip() or None
        note = str(body.get("note") or "").strip() or None
        if match_type not in ("word", "token", "substring", "regex"):
            return jsonify({"error": "Wähle eine gültige Trefferart."}), 400
        if action is not None and action not in ("delete", "warn", "timeout"):
            return jsonify({"error": "Wähle eine gültige Trefferaktion."}), 400
        if note and len(note) > 500:
            return jsonify({"error": "Die Notiz darf höchstens 500 Zeichen lang sein."}), 400
        from bot.features.moderation.raid.matcher import validate_pattern
        valid, message = validate_pattern(pattern, match_type)
        if not valid:
            return jsonify({"error": message}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            duplicate = sb.table("word_filter_entries").select("id").eq(
                "server_id", server_id
            ).eq("pattern", pattern).limit(1).execute()
            if duplicate.data:
                return jsonify({"error": "Dieses Wort steht bereits in der Filterliste."}), 409
            result = sb.table("word_filter_entries").insert({
                "server_id": server_id,
                "pattern": pattern,
                "match_type": match_type,
                "action": action,
                "fuzzy": bool(body.get("fuzzy", True)),
                "bypass_urls": bool(body.get("bypass_urls", True)),
                "bypass_code": bool(body.get("bypass_code", True)),
                "note": note,
                "enabled": bool(body.get("enabled", True)),
                "created_by": str(session["user"].get("id", "web")),
            }).select("*").execute()
            row = (result.data or [None])[0]
            if not row:
                raise RuntimeError("Der Eintrag wurde nicht zurückgegeben.")
            from .app import get_bot_instance
            bot = get_bot_instance()
            cog = bot.get_cog("WordFilterCog") if bot else None
            if cog:
                cog.invalidate(int(server_id))
            return jsonify({"ok": True, "entry": row})
        except Exception as error:
            message = str(error)
            if "duplicate" in message.lower() or "unique" in message.lower():
                return jsonify({"error": "Dieses Wort steht bereits in der Filterliste."}), 409
            return jsonify({"error": message}), 500

    @app.route("/api/setup/wordfilter/<server_id>/entries/<int:entry_id>", methods=["PUT"])
    @login_required
    def api_update_wordfilter_entry(server_id, entry_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "Die Eingaben sind ungültig."}), 400
        pattern = str(body.get("pattern") or "").strip()
        match_type = str(body.get("match_type") or "word").strip()
        action = str(body.get("action") or "").strip() or None
        note = str(body.get("note") or "").strip() or None
        if match_type not in ("word", "token", "substring", "regex"):
            return jsonify({"error": "Wähle eine gültige Trefferart."}), 400
        if action is not None and action not in ("delete", "warn", "timeout"):
            return jsonify({"error": "Wähle eine gültige Trefferaktion."}), 400
        if note and len(note) > 500:
            return jsonify({"error": "Die Notiz darf höchstens 500 Zeichen lang sein."}), 400
        from bot.features.moderation.raid.matcher import validate_pattern
        valid, message = validate_pattern(pattern, match_type)
        if not valid:
            return jsonify({"error": message}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            sb = get_service_supabase()
            existing = sb.table("word_filter_entries").select("id").eq(
                "server_id", server_id
            ).eq("id", entry_id).limit(1).execute()
            if not existing.data:
                return jsonify({"error": "Dieser Filtereintrag wurde nicht gefunden."}), 404
            duplicate = sb.table("word_filter_entries").select("id").eq(
                "server_id", server_id
            ).eq("pattern", pattern).neq("id", entry_id).limit(1).execute()
            if duplicate.data:
                return jsonify({"error": "Dieses Wort steht bereits in der Filterliste."}), 409
            result = sb.table("word_filter_entries").update({
                "pattern": pattern,
                "match_type": match_type,
                "action": action,
                "fuzzy": bool(body.get("fuzzy", True)),
                "bypass_urls": bool(body.get("bypass_urls", True)),
                "bypass_code": bool(body.get("bypass_code", True)),
                "note": note,
                "enabled": bool(body.get("enabled", True)),
            }).eq("server_id", server_id).eq("id", entry_id).select("*").execute()
            row = (result.data or [None])[0]
            if not row:
                raise RuntimeError("Der Eintrag konnte nicht aktualisiert werden.")
            from .app import get_bot_instance
            bot = get_bot_instance()
            cog = bot.get_cog("WordFilterCog") if bot else None
            if cog:
                cog.invalidate(int(server_id))
            return jsonify({"ok": True, "entry": row})
        except Exception as error:
            message = str(error)
            if "duplicate" in message.lower() or "unique" in message.lower():
                return jsonify({"error": "Dieses Wort steht bereits in der Filterliste."}), 409
            return jsonify({"error": message}), 500

    @app.route("/api/setup/wordfilter/<server_id>/entries/<int:entry_id>", methods=["DELETE"])
    @login_required
    def api_delete_wordfilter_entry(server_id, entry_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase
            result = get_service_supabase().table("word_filter_entries").delete().eq(
                "server_id", server_id
            ).eq("id", entry_id).select("id").execute()
            if not result.data:
                return jsonify({"error": "Dieser Filtereintrag wurde nicht gefunden."}), 404
            from .app import get_bot_instance
            bot = get_bot_instance()
            cog = bot.get_cog("WordFilterCog") if bot else None
            if cog:
                cog.invalidate(int(server_id))
            return jsonify({"ok": True})
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    @app.route("/api/setup/wordfilter/<server_id>/test", methods=["POST"])
    @login_required
    def api_test_wordfilter(server_id):
        if not _check_server_access(session["user"], server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            return jsonify({"error": "Die Eingaben sind ungültig."}), 400
        text = str(body.get("text") or "")
        if len(text) > 3000:
            return jsonify({"error": "Der Testtext darf höchstens 3000 Zeichen lang sein."}), 400
        selected_ids = body.get("entry_ids", [])
        selected_only = bool(body.get("selected_only"))
        if not isinstance(selected_ids, list) or len(selected_ids) > 1000:
            return jsonify({"error": "Die Auswahl der Testwörter ist ungültig."}), 400
        try:
            from bot.core.supabase_client import get_service_supabase
            from bot.features.moderation.raid.matcher import build_matcher
            from bot.features.moderation.raid.word_store import WordEntry
            from bot.features.moderation.raid.word_filter import (
                FIX_STICKER_BUG,
                _CUSTOM_EMOJI_RE,
                _MENTION_RE,
            )
            sb = get_service_supabase()
            query = sb.table("word_filter_entries").select("*").eq("server_id", server_id)
            if selected_only and selected_ids:
                valid_ids = []
                for raw_id in selected_ids:
                    try:
                        valid_ids.append(int(raw_id))
                    except (TypeError, ValueError):
                        return jsonify({"error": "Die Auswahl der Testwörter ist ungültig."}), 400
                query = query.in_("id", valid_ids)
            elif selected_only:
                rows = []
            else:
                query = query.eq("enabled", True)
            if not selected_only or selected_ids:
                rows = query.order("id").execute().data or []
            entries = [WordEntry.from_row(row) for row in rows]
            # Ausgewählte Regeln dürfen auch dann probeweise getestet werden,
            # wenn sie gerade deaktiviert sind.
            for entry in entries:
                entry.enabled = True
            allowed = sb.table("word_filter_allow").select("pattern").eq(
                "server_id", server_id
            ).execute().data or []
            matcher = build_matcher(entries, [row.get("pattern", "") for row in allowed])
            checked_text = text
            if FIX_STICKER_BUG:
                checked_text = _CUSTOM_EMOJI_RE.sub(" ", checked_text)
                checked_text = _MENTION_RE.sub(" ", checked_text)
            matches = matcher.check_all(checked_text, limit=30) if checked_text.strip() else []
            config = sb.table("word_filter_config").select("default_action").eq(
                "server_id", server_id
            ).limit(1).execute().data
            default_action = (config[0].get("default_action") if config else None) or "timeout"
            return jsonify({
                "matches": [{
                    "entry_id": match.entry.entry_id,
                    "pattern": match.pattern,
                    "method": match.method,
                    "reason": match.reason,
                    "confidence": round(match.confidence * 100),
                    "matched_text": match.matched_text,
                    "action": match.entry.action or default_action,
                } for match in matches],
                "tested_count": len(entries),
                "sanitized": checked_text != text,
            })
        except Exception as error:
            return jsonify({"error": str(error)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # MODERATION
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/moderation")
    @login_required
    def setup_moderation():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_moderation.html", user=user, server_id=server_id)

    @app.route("/api/setup/moderation/<server_id>", methods=["GET"])
    @login_required
    def api_get_moderation_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            cfg = _get_settings(sb, server_id)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {"moderation_log_channel_id": cfg.get("moderation_log_channel_id")},
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/moderation/<server_id>", methods=["POST"])
    @login_required
    def api_save_moderation_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            _upsert_settings(sb, server_id, {
                "moderation_log_channel_id": body.get("moderation_log_channel_id") or None,
            })
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # SPIELEABENDE
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/spieleabend")
    @login_required
    def setup_spieleabend():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_spieleabend.html", user=user, server_id=server_id)

    @app.route("/api/setup/spieleabend/<server_id>", methods=["GET"])
    @login_required
    def api_get_spieleabend_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            cfg = _get_settings(sb, server_id)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {
                    "ping_role_id":     cfg.get("ping_role_id"),
                    "channel_id":       cfg.get("channel_id"),
                    "delete_role_ids":  cfg.get("delete_role_ids"),
                },
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/spieleabend/<server_id>", methods=["POST"])
    @login_required
    def api_save_spieleabend_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            if not body.get("ping_role_id") or not body.get("channel_id"):
                return jsonify({"error": "Wähle einen Kanal und eine Ping-Rolle."}), 400
            _upsert_settings(sb, server_id, {
                "ping_role_id":    body.get("ping_role_id") or None,
                "channel_id":      body.get("channel_id") or None,
                "delete_role_ids": body.get("delete_role_ids") or "",
            })
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # EVENTS
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/events")
    @login_required
    def setup_events():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_events.html", user=user, server_id=server_id)

    @app.route("/api/setup/events/<server_id>", methods=["GET"])
    @login_required
    def api_get_events_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            cfg = _get_settings(sb, server_id)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {
                    "event_channel_id": cfg.get("event_channel_id"),
                    "event_role_ids":   cfg.get("event_role_ids"),
                },
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/events/<server_id>", methods=["POST"])
    @login_required
    def api_save_events_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            _upsert_settings(sb, server_id, {
                "event_channel_id": body.get("event_channel_id") or None,
                "event_role_ids":   body.get("event_role_ids") or "",
            })
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # ROLLEN
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/rollen")
    @login_required
    def setup_rollen():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_rollen.html", user=user, server_id=server_id)

    @app.route("/api/setup/rollen/<server_id>", methods=["GET"])
    @login_required
    def api_get_rollen_modules(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb    = get_supabase()
            rows  = sb.table("role_modules").select("*").eq("guild_id", server_id).execute().data or []
            guild = _cached_guild(server_id)
            return jsonify({
                "modules": rows,
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/rollen/<server_id>", methods=["POST"])
    @login_required
    def api_add_rolle_module(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.utils.role_assignment import can_configure_role_from_api
            from .ticket_setup_routes import _discord_admin_on_server
            admin = lambda u, sid: _discord_admin_on_server(u, sid, _bot_get, _cached_guild, _is_mbl)
            body = request.get_json(silent=True) or {}
            if not can_configure_role_from_api(user, server_id, body.get("role_id", ""), _bot_get, admin):
                return jsonify({"error": "Diese Rolle darfst du nicht zur Selbstvergabe freigeben."}), 403
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            result = sb.table("role_modules").insert({
                "guild_id":     server_id,
                "role_id":      body.get("role_id", ""),
                "role_name":    body.get("role_name", ""),
                "role_desc":    body.get("role_desc", ""),
                "channel_id":   body.get("channel_id", ""),
                "display_name": body.get("display_name", ""),
            }).execute()
            return jsonify({"ok": True, "module_id": result.data[0]["id"] if result.data else None})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/rollen/<server_id>/<int:module_id>", methods=["DELETE"])
    @login_required
    def api_delete_rolle_module(server_id, module_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb = get_supabase()
            sb.table("role_modules").delete().eq("id", module_id).eq("guild_id", server_id).execute()
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # LEVEL
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/level")
    @login_required
    def setup_level():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_level.html", user=user, server_id=server_id)

    @app.route("/api/setup/level/<server_id>", methods=["GET"])
    @login_required
    def api_get_level_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            cfg = _get_settings(sb, server_id)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {
                    "level_channel_id": cfg.get("level_channel_id"),
                    "levels_enabled":   cfg.get("levels_enabled", True),
                },
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/level/<server_id>", methods=["POST"])
    @login_required
    def api_save_level_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            _upsert_settings(sb, server_id, {
                "level_channel_id": body.get("level_channel_id") or None,
                "levels_enabled":   bool(body.get("levels_enabled", True)),
            })
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # STREAM NOTIFICATIONS
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/streamnotifications")
    @login_required
    def setup_streamnotifications():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_streamnotifications.html", user=user, server_id=server_id)

    @app.route("/api/setup/streamnotifications/<server_id>", methods=["GET"])
    @login_required
    def api_get_streamnotifications_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb = get_supabase()
            cfg_row = sb.table("stream_notifications_config").select("*").eq("guild_id", server_id).execute()
            cfg = cfg_row.data[0] if cfg_row.data else {}
            rows = sb.table("stream_notifications_accounts").select("*").eq("guild_id", server_id).execute().data or []
            # Invitation tokens must never leave the server. The dashboard only
            # needs display/status data; accept/decline remains a Discord DM.
            account_fields = (
                "id", "platform", "account_id", "account_name", "stream_url",
                "channel_id", "alert_enabled", "enabled", "is_live",
                "invitation_status", "last_check_at", "last_error",
                "last_viewer_count", "recording_url", "stream_ended_at",
            )
            accounts = [
                {field: row.get(field) for field in account_fields}
                for row in rows
            ]
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {
                    "channel_id": cfg.get("channel_id"),
                    "enabled":    cfg.get("enabled", True),
                    "mention_role_id": cfg.get("mention_role_id"),
                    "streamer_role_id": cfg.get("streamer_role_id"),
                    "live_role_id": cfg.get("live_role_id"),
                    "log_channel_id": cfg.get("log_channel_id"),
                },
                "accounts": accounts,
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/streamnotifications/<server_id>", methods=["POST"])
    @login_required
    def api_save_streamnotifications_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            enabled = body.get("enabled", True)
            data = {
                "guild_id":   server_id,
                "channel_id": body.get("channel_id") or None,
                "enabled":    enabled if isinstance(enabled, bool) else str(enabled).lower() in {"1", "true", "on"},
            }
            existing = sb.table("stream_notifications_config").select("guild_id").eq("guild_id", server_id).execute()
            if existing.data:
                sb.table("stream_notifications_config").update(data).eq("guild_id", server_id).execute()
            else:
                sb.table("stream_notifications_config").insert(data).execute()
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # GEBURTSTAGE
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/geburtstage")
    @login_required
    def setup_geburtstage():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_geburtstage.html", user=user, server_id=server_id)

    @app.route("/api/setup/geburtstage/<server_id>", methods=["GET"])
    @login_required
    def api_get_geburtstage_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb  = get_supabase()
            cfg = _get_settings(sb, server_id)
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {"birthday_channel_id": cfg.get("birthday_channel_id")},
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/geburtstage/<server_id>", methods=["POST"])
    @login_required
    def api_save_geburtstage_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            _upsert_settings(sb, server_id, {
                "birthday_channel_id": body.get("birthday_channel_id") or None,
            })
            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    # ══════════════════════════════════════════════════════════════════════════
    # WEB DASHBOARD
    # ══════════════════════════════════════════════════════════════════════════

    @app.route("/dashboard/setup/webdashboard")
    @login_required
    def setup_webdashboard():
        user      = session["user"]
        server_id = request.args.get("server_id", "")
        return render_template("setup_webdashboard.html", user=user, server_id=server_id)

    @app.route("/api/setup/webdashboard/<server_id>", methods=["GET"])
    @login_required
    def api_get_webdashboard_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb = get_supabase()
            t_row = sb.table("ticket_servers").select("web_admin_role_ids").eq("server_id", server_id).execute()
            a_row = sb.table("application_servers").select("web_admin_role_ids").eq("server_id", server_id).execute()
            t_cfg = t_row.data[0] if t_row.data else {}
            a_cfg = a_row.data[0] if a_row.data else {}
            guild = _cached_guild(server_id)
            return jsonify({
                "config": {
                    "ticket_available": bool(t_row.data),
                    "application_available": bool(a_row.data),
                    "ticket_web_admin_role_ids":    t_cfg.get("web_admin_role_ids", ""),
                    "application_web_admin_role_ids": a_cfg.get("web_admin_role_ids", ""),
                },
                "guild": {"name": guild.get("name", server_id) if guild else server_id, "icon": _guild_icon_url(guild) if guild else None},
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/setup/webdashboard/<server_id>", methods=["POST"])
    @login_required
    def api_save_webdashboard_config(server_id):
        user = session["user"]
        if not _check_server_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            sb   = get_supabase()
            body = request.get_json() or {}
            changes = []
            for area in ("ticket", "application"):
                key = f"{area}_web_admin_role_ids"
                if key not in body and "web_admin_role_ids" not in body:
                    continue
                roles = body.get(key, body.get("web_admin_role_ids")) or ""
                table = sb.table(f"{area}_servers")
                if table.select("server_id").eq("server_id", server_id).execute().data:
                    changes.append((table, roles))
                elif key in body and roles:
                    return jsonify({"error": "Richte zuerst das zugehörige System ein."}), 409
            if not changes:
                return jsonify({"error": "Richte zuerst Tickets oder Bewerbungen ein."}), 409
            for table, roles in changes:
                table.update({"web_admin_role_ids": roles}).eq("server_id", server_id).execute()

            return jsonify({"ok": True})
        except Exception as e:
            return jsonify({"error": str(e)}), 500
