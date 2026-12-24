"""Independent setup for Discord channel-follow announcements."""

from __future__ import annotations

import re

from flask import jsonify, render_template, request, session


def register_cc_announcement_setup_routes(app, login_required, is_mbl, cached_guild, guild_icon_url, bot_get):
    def has_access(user: dict, server_id: str) -> bool:
        from .ticket_setup_routes import _discord_admin_on_server
        from .role_access import setup_allowed
        admin = lambda u, sid: _discord_admin_on_server(u, sid, bot_get, cached_guild, is_mbl)
        return setup_allowed(user, server_id, "cc-announcements", admin, bot_get)

    @app.route("/dashboard/setup/cc-announcements")
    @login_required
    def setup_cc_announcements():
        user = session["user"]
        server_id = request.args.get("server_id", "")
        if not server_id or not has_access(user, server_id):
            return render_template("error.html", code=403, title="Kein Zugriff",
                                   icon="🚫", msg="Du hast keine Berechtigung."), 403
        return render_template("setup_cc_announcements.html", user=user, server_id=server_id)

    @app.route("/api/setup/cc-announcements/<server_id>", methods=["GET"])
    @login_required
    def get_cc_announcements(server_id):
        user = session["user"]
        if not has_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            row = (get_supabase().table("cc_announcement_config").select("*")
                   .eq("server_id", server_id).limit(1).execute())
            guild = cached_guild(server_id)
            return jsonify({
                "config": row.data[0] if row.data else None,
                "guild": {"name": guild.get("name", server_id) if guild else server_id,
                          "icon": guild_icon_url(guild) if guild else None},
            })
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @app.route("/api/setup/cc-announcements/<server_id>", methods=["POST"])
    @login_required
    def save_cc_announcements(server_id):
        user = session["user"]
        if not has_access(user, server_id):
            return jsonify({"error": "Kein Zugriff"}), 403
        body = request.get_json(silent=True) or {}
        raw_guild_ids = str(body.get("allowed_source_guild_ids") or "")
        guild_ids = list(dict.fromkeys(part.strip() for part in re.split(r"[,\s]+", raw_guild_ids) if part.strip()))
        if len(guild_ids) > 10 or any(not re.fullmatch(r"\d{15,22}", value) for value in guild_ids):
            return jsonify({"error": "Quellserver-IDs müssen Discord-IDs sein (höchstens 10)."}), 400

        names = (
            "updates_source_channel_id", "updates_target_channel_id",
            "survival_events_source_channel_id", "survival_events_target_channel_id",
            "cc_events_role_id", "survival_role_id",
        )
        ids = {name: str(body.get(name) or "").strip() or None for name in names}
        if any(value and not re.fullmatch(r"\d{15,22}", value) for value in ids.values()):
            return jsonify({"error": "Kanal- und Rollen-IDs müssen gültige Discord-IDs sein."}), 400
        enabled = bool(body.get("enabled", False))
        if enabled and not guild_ids:
            return jsonify({"error": "Mindestens eine Quellserver-ID ist erforderlich."}), 400
        if enabled and not any(ids[name] for name in (
            "updates_source_channel_id", "updates_target_channel_id",
            "survival_events_source_channel_id", "survival_events_target_channel_id",
        )):
            return jsonify({"error": "Mindestens ein Quell- oder Zielkanal muss konfiguriert sein."}), 400
        if (ids["updates_target_channel_id"] and ids["updates_target_channel_id"] == ids["survival_events_target_channel_id"]
                and not (ids["updates_source_channel_id"] and ids["survival_events_source_channel_id"])):
            return jsonify({"error": "Bei gemeinsamem Zielkanal müssen beide ursprünglichen Quellkanäle angegeben werden."}), 400

        data = {
            "server_id": server_id,
            "enabled": enabled,
            "allowed_source_guild_ids": ",".join(guild_ids),
            **ids,
            "world_event_keywords": str(body.get("world_event_keywords") or "")[:4000],
            "survival_update_keywords": str(body.get("survival_update_keywords") or "")[:4000],
        }
        try:
            from bot.core.supabase_client import get_service_supabase as get_supabase
            get_supabase().table("cc_announcement_config").upsert(data, on_conflict="server_id").execute()
            return jsonify({"ok": True})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500
