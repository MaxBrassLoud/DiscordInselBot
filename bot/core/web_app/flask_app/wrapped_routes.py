"""Authorized dashboard views for aggregate Wrapped statistics and release."""

from dataclasses import asdict
from datetime import datetime, timezone

from flask import jsonify, render_template, request, session

from bot.features.wrapped.service import build_year_summary


def register_wrapped_routes(app, login_required, service_sb, is_mbl, access_rank,
                            all_server_ids, cached_guild, logger, service_rpc):
    def admin_servers(user):
        candidates = all_server_ids() if is_mbl(user) else (user.get("server_roles") or {}).keys()
        return [str(sid) for sid in candidates if access_rank(user, str(sid)) >= 2]

    def valid_year(value):
        try:
            year = int(value)
        except (ValueError, TypeError):
            return None
        return year if 2020 <= year <= datetime.now(timezone.utc).year else None

    @app.route("/dashboard/wrapped")
    @login_required
    def dashboard_wrapped():
        user = session["user"]
        allowed = admin_servers(user)
        if not allowed:
            return render_template("error.html", code=403, title="Kein Zugriff",
                                   icon="🔒", msg="Du hast keine Wrapped-Verwaltungsrechte."), 403
        selected = request.args.get("server_id") or allowed[0]
        if selected not in allowed:
            return jsonify({"error": "Kein Zugriff"}), 403
        servers = []
        for sid in allowed:
            guild = cached_guild(sid) or {}
            servers.append({"id": sid, "name": guild.get("name") or sid})
        return render_template("wrapped.html", user=user, servers=servers, server_id=selected,
                               year=datetime.now(timezone.utc).year, moderation_access=True,
                               is_mbl=is_mbl(user))

    @app.route("/api/wrapped/overview")
    @login_required
    def api_wrapped_overview():
        sid = request.args.get("server_id", "")
        year = valid_year(request.args.get("year"))
        if sid not in admin_servers(session["user"]):
            return jsonify({"error": "Kein Zugriff"}), 403
        if year is None:
            return jsonify({"error": "Ungültiges Jahr"}), 400
        try:
            result = service_rpc(
                "wrapped_dashboard_overview", {"p_server_id": sid, "p_year": year}
            ).execute()
            return jsonify(result.data or {})
        except Exception as error:
            logger.error("[wrapped] Serverübersicht fehlgeschlagen: %s", error)
            return jsonify({"error": "Wrapped-Daten konnten nicht geladen werden."}), 503

    @app.route("/api/wrapped/daily")
    @login_required
    def api_wrapped_daily():
        sid = request.args.get("server_id", "")
        year = valid_year(request.args.get("year"))
        user_id = request.args.get("user_id", "")
        if sid not in admin_servers(session["user"]):
            return jsonify({"error": "Kein Zugriff"}), 403
        if year is None:
            return jsonify({"error": "Ungültiges Jahr"}), 400
        if user_id and not user_id.isdigit():
            return jsonify({"error": "Ungültige Nutzer-ID"}), 400
        try:
            table = "wrapped_user_daily" if user_id else "wrapped_guild_daily"
            query = (service_sb(table).select("activity_date,messages,voice_seconds")
                     .eq("server_id", sid).gte("activity_date", f"{year}-01-01")
                     .lt("activity_date", f"{year + 1}-01-01"))
            if user_id:
                query = query.eq("user_id", user_id)
            rows = query.execute().data or []
            rows.sort(key=lambda row: str(row.get("activity_date") or ""))
            return jsonify({"days": rows})
        except Exception as error:
            logger.error("[wrapped] Tagesübersicht fehlgeschlagen: %s", error)
            return jsonify({"error": "Wrapped-Daten konnten nicht geladen werden."}), 503

    @app.route("/api/wrapped/users")
    @login_required
    def api_wrapped_users():
        sid = request.args.get("server_id", "")
        year = valid_year(request.args.get("year"))
        if sid not in admin_servers(session["user"]):
            return jsonify({"error": "Kein Zugriff"}), 403
        if year is None:
            return jsonify({"error": "Ungültiges Jahr"}), 400
        try:
            rows = (service_sb("wrapped_user_daily").select("user_id")
                    .eq("server_id", sid).gte("activity_date", f"{year}-01-01")
                    .lt("activity_date", f"{year + 1}-01-01").execute().data or [])
            users = sorted({str(row["user_id"]) for row in rows if row.get("user_id")})
            return jsonify({"users": users})
        except Exception as error:
            logger.error("[wrapped] Nutzerliste fehlgeschlagen: %s", error)
            return jsonify({"error": "Nutzerliste konnte nicht geladen werden."}), 503

    @app.route("/api/wrapped/release", methods=["POST"])
    @login_required
    def api_wrapped_release():
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            return jsonify({"error": "Ungültige Anfrage"}), 400
        sid = str(payload.get("server_id") or "")
        year = valid_year(payload.get("year"))
        if sid not in admin_servers(session["user"]):
            return jsonify({"error": "Kein Zugriff"}), 403
        if year is None:
            return jsonify({"error": "Ungültiges Jahr"}), 400
        try:
            service_sb("wrapped_releases").upsert(
                {"server_id": sid, "year": year, "released_by": str(session["user"]["id"])},
                on_conflict="server_id,year", ignore_duplicates=True,
            ).execute()
            return jsonify({"ok": True})
        except Exception as error:
            logger.error("[wrapped] Freigabe fehlgeschlagen: %s", error)
            return jsonify({"error": "Wrapped konnte nicht gestartet werden."}), 503

    @app.route("/api/wrapped/user/<user_id>")
    @login_required
    def api_wrapped_user(user_id):
        if not user_id.isdigit():
            return jsonify({"error": "Ungültige Nutzer-ID"}), 400
        year = valid_year(request.args.get("year"))
        if year is None:
            return jsonify({"error": "Ungültiges Jahr"}), 400
        user = session["user"]
        allowed = set(admin_servers(user))
        if str(user.get("id")) == user_id:
            allowed.update(str(sid) for sid in (user.get("server_roles") or {}))
        if not allowed:
            return jsonify({"error": "Kein Zugriff"}), 403
        try:
            summaries = []
            for sid in sorted(allowed):
                rows = (service_sb("wrapped_user_daily").select("*").eq("server_id", sid)
                        .eq("user_id", user_id).gte("activity_date", f"{year}-01-01")
                        .lt("activity_date", f"{year + 1}-01-01").execute().data or [])
                if rows:
                    guild = cached_guild(sid) or {}
                    summaries.append({"server_id": sid, "server_name": guild.get("name") or sid,
                                      **asdict(build_year_summary(year, rows))})
            return jsonify({"summaries": summaries})
        except Exception as error:
            logger.error("[wrapped] Nutzerübersicht fehlgeschlagen: %s", error)
            return jsonify({"error": "Wrapped-Daten konnten nicht geladen werden."}), 503
