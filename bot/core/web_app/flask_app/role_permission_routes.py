"""Administrator-only editor for per-role bot permissions."""
import secrets

from flask import jsonify, render_template, request, session

from bot.core.role_permissions import (
    SETUP_FEATURES, load_role_permissions, permission_catalog, save_role_permissions, valid_override,
)
from .role_access import setup_allowed
from .ticket_setup_routes import _discord_admin_on_server


def register_role_permission_routes(app, login_required, is_mbl, bot_get, cached_guild):
    def authorized(guild_id):
        return (str(guild_id).isdigit() and
                _discord_admin_on_server(session["user"], guild_id, bot_get, cached_guild, is_mbl))

    @app.route("/api/setup/access/<guild_id>/<feature>")
    @login_required
    def api_setup_access(guild_id, feature):
        if feature not in SETUP_FEATURES or not guild_id.isdigit():
            return jsonify({"error": "Unbekannte Einrichtung."}), 404
        admin = lambda user, sid: _discord_admin_on_server(user, sid, bot_get, cached_guild, is_mbl)
        user = session["user"]
        if not setup_allowed(user, guild_id, feature, admin, bot_get, method="GET"):
            return jsonify({"error": "Kein Zugriff."}), 403
        return jsonify({"can_edit": setup_allowed(user, guild_id, feature, admin, bot_get, method="POST")})

    @app.route("/dashboard/setup/role-permissions")
    @login_required
    def setup_role_permissions():
        guild_id = request.args.get("server_id", "")
        if not authorized(guild_id):
            return render_template("error.html", code=403, title="Kein Zugriff",
                                   icon="🔐", msg="Nur Administratoren und MBL haben Zugriff."), 403
        token = session.setdefault("_role_permissions_csrf", secrets.token_urlsafe(32))
        return render_template("setup_role_permissions.html", user=session["user"],
                               server_id=guild_id, csrf_token=token)

    @app.route("/api/setup/role-permissions/<guild_id>", methods=["GET", "PUT"])
    @login_required
    def api_role_permissions(guild_id):
        if not authorized(guild_id):
            return jsonify({"error": "Nur Administratoren und MBL haben Zugriff."}), 403
        if request.method == "PUT":
            expected = session.get("_role_permissions_csrf", "")
            supplied = request.headers.get("X-Role-CSRF", "")
            if not expected or not secrets.compare_digest(expected, supplied):
                return jsonify({"error": "Sicherheitsprüfung fehlgeschlagen. Bitte Seite neu laden."}), 403
        roles = bot_get(f"/guilds/{guild_id}/roles")
        if not isinstance(roles, list):
            return jsonify({"error": "Discord-Rollen konnten nicht geladen werden."}), 503
        try:
            if request.method == "GET":
                grants = load_role_permissions(guild_id, fresh=True)
                return jsonify({
                    "roles": [{"id": str(r["id"]), "name": r.get("name", ""),
                               "position": r.get("position", 0), "color": r.get("color", 0)}
                              for r in sorted(roles, key=lambda r: r.get("position", 0), reverse=True)],
                    "catalog": permission_catalog(),
                    "grants": {role: sorted(keys) for role, keys in grants.items()},
                })
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                return jsonify({"error": "Ungültige Eingabe."}), 400
            role_id, keys = str(body.get("role_id") or ""), body.get("permissions")
            if role_id not in {str(role["id"]) for role in roles}:
                return jsonify({"error": "Diese Rolle gehört nicht zum Server."}), 400
            if (not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
                    or not all(valid_override(key) for key in keys)):
                return jsonify({"error": "Unbekannte Berechtigung."}), 400
            from bot.core.role_permissions import ALL_BOT_PERMISSIONS
            if ALL_BOT_PERMISSIONS in keys and any(not key.startswith("deny:") and key != ALL_BOT_PERMISSIONS for key in keys):
                return jsonify({"error": "Vollzugriff kann nur mit Verweigerungen kombiniert werden."}), 400
            save_role_permissions(guild_id, role_id, keys, str(session["user"]["id"]))
            return jsonify({"ok": True})
        except Exception:
            app.logger.exception("Rollenrechte konnten nicht verarbeitet werden")
            return jsonify({"error": "Rollenrechte konnten nicht geladen oder gespeichert werden. "
                                     "Bitte die Datenbankmigration prüfen."}), 503
