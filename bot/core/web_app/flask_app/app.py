"""
bot/core/web_app/flask_app/app.py
===================================
FIXES:
  - [CRITICAL] FLASK_SECRET_KEY: App-Start wird abgebrochen wenn Key fehlt
    oder der unsichere Fallback (token_hex) verwendet wird
  - [CRITICAL] Open Redirect: session["next"] wird auf same-origin geprüft
    bevor redirect ausgeführt wird
  - [CRITICAL] Thread-safe Caches mit threading.RLock
  - [MEDIUM]   added_users NULL-Check in Supabase-Query
"""

from __future__ import annotations

import os
import secrets
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlencode, urlsplit
from cryptography.fernet import Fernet, InvalidToken
try:
    from werkzeug.urls import url_parse
except ImportError:
    from urllib.parse import urlparse as url_parse

import requests
from supabase import ClientOptions, create_client
from flask import (
    Flask, render_template, redirect, url_for,
    request, session, jsonify, g, send_from_directory, has_request_context,
)
from bot.core.supabase_client import (
    bind_user_access_token,
    get_service_supabase as _get_service_supabase,
    get_supabase as _get_context_supabase,
    init_supabase as _init_shared_supabase,
    reset_user_access_token,
)
from bot.utils.logger import get_logger

# ══════════════════════════════════════════════════════════════════════════════
# Konfiguration
# ══════════════════════════════════════════════════════════════════════════════

_LOOPBACK_WEB_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def _resolve_web_base_url() -> str:
    """Return the public dashboard URL, with a safe Render production fallback.

    ``WEB_BASE_URL`` stays authoritative for local development and every
    non-Render deployment.  Render exposes the canonical public URL as
    ``RENDER_EXTERNAL_URL``.  If a production Render service accidentally
    retains a loopback ``WEB_BASE_URL`` (for example ``localhost:3000``), use
    Render's public URL instead so OAuth can never send a user back to a local
    browser address.
    """
    configured_url = os.getenv("WEB_BASE_URL", "").strip().rstrip("/")
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")

    configured_host = urlsplit(configured_url).hostname if configured_url else None
    if render_url and configured_host in _LOOPBACK_WEB_HOSTS:
        return render_url
    return configured_url or render_url or "http://localhost:5000"


WEB_BASE_URL = _resolve_web_base_url()

app = Flask(__name__)

_bot_instance = None

def set_bot_instance(bot):
    """Wird von server.py aufgerufen, sobald der Bot erstellt wurde."""
    global _bot_instance
    _bot_instance = bot

def get_bot_instance():
    """Callback für Feature-Routen und andere Module."""
    return _bot_instance

# ── [FIX CRITICAL] Secret-Key Pflichtprüfung ─────────────────────────────────
_SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "")
if not _SECRET_KEY:
    print(
        "[FATAL] FLASK_SECRET_KEY ist nicht gesetzt!\n"
        "Setze einen sicheren Wert in der .env Datei:\n"
        "  FLASK_SECRET_KEY=" + secrets.token_hex(32) + "\n"
        "App wird beendet.",
        file=sys.stderr,
    )
    sys.exit(1)

if len(_SECRET_KEY) < 32:
    print(
        "[FATAL] FLASK_SECRET_KEY muss mindestens 32 Zeichen lang sein.\n"
        "App wird beendet.",
        file=sys.stderr,
    )
    sys.exit(1)

app.secret_key = _SECRET_KEY

try:
    _session_days = max(1, int(os.getenv("DASHBOARD_SESSION_DAYS", "14")))
except ValueError:
    _session_days = 14

app.config.update(
    # Use a dedicated, long-lived but server-verifiable dashboard session.  The
    # browser only receives Flask's signed, HttpOnly cookie; the corresponding
    # session record can be revoked centrally in Supabase.
    SESSION_COOKIE_NAME="insel_dashboard_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_REFRESH_EACH_REQUEST=True,
    PERMANENT_SESSION_LIFETIME=timedelta(days=_session_days),
    # Local HTTP development must keep working; production HTTPS cookies are
    # never sent over an unencrypted connection.
    SESSION_COOKIE_SECURE=WEB_BASE_URL.startswith("https://"),
)

# ══════════════════════════════════════════════════════════════════════════════
# Rate Limiter (in-memory, pro IP)
# ══════════════════════════════════════════════════════════════════════════════
_rate_limits: dict[str, list[float]] = {}
_rate_limit_lock = threading.Lock()
RATE_LIMIT_WINDOW = 30  # Sekunden
RATE_LIMIT_MAX_REQUESTS = 480  # pro Fenster

def _check_rate_limit(ip: str) -> bool:
    """Prüft ob die IP das Rate-Limit überschritten hat. Gibt True zurück wenn erlaubt."""
    now = time.time()
    with _rate_limit_lock:
        timestamps = _rate_limits.get(ip, [])
        # Alte Einträge entfernen
        timestamps = [t for t in timestamps if now - t < RATE_LIMIT_WINDOW]
        if len(timestamps) >= RATE_LIMIT_MAX_REQUESTS:
            return False
        timestamps.append(now)
        _rate_limits[ip] = timestamps
    return True

@app.before_request
def _enforce_rate_limit():
    if request.path.startswith("/static/"):
        return
    ip = request.remote_addr or "unknown"
    if not _check_rate_limit(ip):
        return jsonify({"error": "Zu viele Anfragen. Bitte später erneut versuchen."}), 429


@app.before_request
def _reject_cross_site_writes():
    """Block browser requests that try to mutate a signed-in session cross-site."""
    if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return jsonify({"error": "Cross-site request blocked"}), 403


@app.before_request
def _validate_persistent_dashboard_session():
    """Keep Flask's cookie session tied to a revocable Supabase record.

    Existing sessions from before this rollout are migrated lazily.  If the
    migration has not been applied yet, a marker prevents an avoidable failed
    database write on every page request while retaining the previous login
    behaviour.
    """
    if request.path.startswith("/static/"):
        return
    user = session.get("user")
    if not user:
        return
    session_id = session.get("dashboard_session_id")
    if not session_id:
        # RLS mode never degrades to a service-role request.  A legacy or
        # incomplete browser cookie must authenticate again before it can
        # reach a dashboard route.
        if DASHBOARD_AUTH_MODE == "supabase":
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify({"error": "Dashboard-Sitzung fehlt"}), 401
            return redirect(url_for("login"))
        if not session.get("dashboard_identity_store_unavailable"):
            _upsert_dashboard_user(user, is_login=False)
            session_id = _create_dashboard_session(user)
            if session_id:
                session["dashboard_session_id"] = session_id
                session["_dashboard_session_touched_at"] = time.time()
            else:
                session["dashboard_identity_store_unavailable"] = True
            session.modified = True
        return

    active = _dashboard_session_is_active(session_id, str(user.get("id") or ""))
    if active is False:
        # Preserve a concurrently running public vote session, but remove the
        # dashboard identity immediately when it has been revoked or expired.
        session.pop("user", None)
        session.pop("dashboard_session_id", None)
        session.pop("_dashboard_session_touched_at", None)
        session.pop("dashboard_identity_store_unavailable", None)
        session.modified = True
    elif active is None and DASHBOARD_AUTH_MODE == "supabase":
        # An unavailable session store is not an authorization grant.  Do not
        # silently continue with a service-role client while it is down.
        if request.path.startswith("/api/"):
            return jsonify({"error": "Sitzung kann derzeit nicht geprüft werden"}), 503
        return render_template("error.html", code=503, title="Dienst nicht verfügbar",
                               icon="⏳", msg="Die Sitzung kann derzeit nicht geprüft werden."), 503
    elif active is True and time.time() - float(session.get("_dashboard_session_touched_at", 0)) > 900:
        _touch_dashboard_session(session_id, str(user.get("id") or ""))
        session["_dashboard_session_touched_at"] = time.time()
        session.modified = True


@app.before_request
def _bind_supabase_rls_context():
    """Bind the authenticated user's JWT before any route touches Supabase."""
    if request.path.startswith("/static/"):
        return
    # These routes deliberately use server-side capability checks (a voting or
    # feature token), not a dashboard Auth identity. Do not let an unrelated
    # dashboard cookie alter their data-access mode.
    if (
        request.path.startswith("/vote/")
        or request.path.startswith("/api/vote/")
        or request.path.startswith("/open-api/")
        or request.path in {"/feature-suggest", "/feature-suggest/view"}
        or request.path.startswith("/api/feature-suggest/submit")
        or request.path.startswith("/api/feature-suggest/mine-by-token")
    ):
        return
    user = session.get("user")
    session_id = session.get("dashboard_session_id")
    if not user:
        return
    if not session_id or not user.get("auth_user_id"):
        if DASHBOARD_AUTH_MODE == "supabase":
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify({"error": "Supabase-Sitzung fehlt"}), 401
            return redirect(url_for("login"))
        return
    try:
        access_token = _rls_access_token_for_session(session_id, user)
    except DashboardRlsTokenUnavailable as exc:
        log.warning("[auth] Dashboard-Sitzung bleibt erhalten, RLS-Zugriff ist derzeit nicht möglich: %s", exc)
        if request.path.startswith("/api/"):
            return jsonify({"error": "Sitzung kann derzeit nicht sicher wiederhergestellt werden"}), 503
        return render_template(
            "error.html",
            code=503,
            title="Sitzung vorübergehend nicht verfügbar",
            icon="⏳",
            msg="Die sichere Sitzung kann derzeit nicht wiederhergestellt werden. Bitte später erneut versuchen.",
        ), 503
    if not access_token:
        if DASHBOARD_AUTH_MODE == "supabase":
            _revoke_dashboard_session(session_id)
            session.clear()
            if request.path.startswith("/api/"):
                return jsonify({"error": "Supabase-Sitzung abgelaufen"}), 401
            return redirect(url_for("login"))
        return
    g.supabase_rls_markers = bind_user_access_token(access_token)


@app.after_request
def _protect_authenticated_responses(response):
    """Never let a proxy/CDN cache pages that carry an authenticated cookie."""
    if session.get("user"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    return response


@app.after_request
def _clear_supabase_rls_context(response):
    markers = getattr(g, "supabase_rls_markers", None)
    if markers is not None:
        reset_user_access_token(markers)
    return response

DISCORD_API   = "https://discord.com/api/v10"
CLIENT_ID     = os.getenv("DISCORD_CLIENT_ID", "")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
BOT_TOKEN     = os.getenv("DISCORD_TOKEN", "")
# MBL is kept as a backwards-compatible name.  Prefer the explicit name in
# deployments so it is clear that this is a Discord snowflake, not a username.
MBL_ID        = os.getenv("MBL_DISCORD_ID", "").strip() or os.getenv("MBL", "").strip()
SUPABASE_URL  = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = (
    os.getenv("SUPABASE_SECRET_KEY", "").strip()
    or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    or os.getenv("SUPABASE_KEY", "").strip()
)
SUPABASE_PUBLIC_KEY = (
    os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    or os.getenv("SUPABASE_PUBLIC_KEY", "").strip()
    or os.getenv("SUPABASE_ANON_KEY", "").strip()
)
# Supabase Auth is the secure default.  A temporary ``discord`` value remains
# available only for a staged rollout of installations that have not yet
# configured the Discord provider in Supabase Auth.
DASHBOARD_AUTH_MODE = os.getenv("DASHBOARD_AUTH_MODE", "supabase").strip().lower()
# Voting inherits the secure dashboard default.  ``discord`` is available only
# as an explicit, temporary migration setting for installations that have not
# yet enabled the Discord provider in Supabase Auth.
VOTING_AUTH_MODE = os.getenv("VOTING_AUTH_MODE", DASHBOARD_AUTH_MODE).strip().lower()
_DASHBOARD_TOKEN_ENCRYPTION_KEY = os.getenv("DASHBOARD_TOKEN_ENCRYPTION_KEY", "").strip()

MEMBER_CACHE_TTL = 300
GUILD_CACHE_TTL  = 300
PERM_CACHE_TTL   = 60
ROLES_REFRESH    = 120

import logging
log = get_logger("insel_web")
log.setLevel(logging.DEBUG)

# ══════════════════════════════════════════════════════════════════════════════
# Supabase: Service-Client + request-scoped RLS-Client
# ══════════════════════════════════════════════════════════════════════════════

_supabase_init_lock = threading.Lock()

def get_supabase():
    """Get the RLS client for a bound web request, else the service client."""
    _ensure_supabase_clients()
    return _get_context_supabase()


def get_service_supabase():
    """Get the service client for identity/session provisioning only."""
    _ensure_supabase_clients()
    return _get_service_supabase()


def _ensure_supabase_clients() -> None:
    with _supabase_init_lock:
        try:
            _get_service_supabase()
        except RuntimeError:
            _init_shared_supabase(
                SUPABASE_URL,
                SUPABASE_SERVICE_ROLE_KEY,
                SUPABASE_PUBLIC_KEY,
            )

def sb(table: str):
    return get_supabase().table(table)


def service_sb(table: str):
    return get_service_supabase().table(table)


# ══════════════════════════════════════════════════════════════════════════════
# Persistente Dashboard-Identitäten und -Sitzungen
# ══════════════════════════════════════════════════════════════════════════════

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_public_auth_client():
    if not SUPABASE_URL or not SUPABASE_PUBLIC_KEY:
        raise RuntimeError("SUPABASE_PUBLIC_KEY fehlt für Supabase Auth/RLS.")
    return create_client(
        SUPABASE_URL,
        SUPABASE_PUBLIC_KEY,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def _session_cipher() -> Fernet:
    if not _DASHBOARD_TOKEN_ENCRYPTION_KEY:
        raise RuntimeError("DASHBOARD_TOKEN_ENCRYPTION_KEY fehlt für Supabase-Auth-Sitzungen.")
    try:
        return Fernet(_DASHBOARD_TOKEN_ENCRYPTION_KEY.encode("ascii"))
    except (TypeError, ValueError) as exc:
        raise RuntimeError("DASHBOARD_TOKEN_ENCRYPTION_KEY ist kein gültiger Fernet-Key.") from exc


def _encrypt_session_token(value: str) -> str:
    return _session_cipher().encrypt(value.encode("utf-8")).decode("ascii")


def _decrypt_session_token(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return _session_cipher().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, RuntimeError, ValueError) as exc:
        log.warning("[auth] Gespeichertes Supabase-Token ist ungültig: %s", exc)
        return None


def _supabase_session_fields(auth_session) -> dict:
    """Keep Supabase tokens encrypted in the server-side session row only."""
    expires_at = getattr(auth_session, "expires_at", None)
    expires_at_iso = None
    if expires_at:
        try:
            expires_at_iso = datetime.fromtimestamp(float(expires_at), tz=timezone.utc).isoformat()
        except (TypeError, ValueError, OSError):
            pass
    return {
        "supabase_access_token": _encrypt_session_token(auth_session.access_token),
        "supabase_refresh_token": _encrypt_session_token(auth_session.refresh_token),
        "supabase_access_token_expires_at": expires_at_iso,
    }


def _upsert_dashboard_user(user: dict, *, is_login: bool) -> bool:
    """Persist the Discord identity without exposing it to browser clients.

    The table is intentionally accessed with the backend Supabase key only.
    A missing migration must not lock legitimate staff out of the dashboard,
    therefore failures are logged and the existing signed-cookie login remains
    available until the schema has been applied.
    """
    uid = str(user.get("id") or "")
    if not uid:
        return False
    now = _utc_now().isoformat()
    try:
        previous = service_sb("dashboard_users").select("login_count").eq(
            "discord_id", uid
        ).limit(1).execute().data or []
        payload = {
            "discord_id": uid,
            "username": str(user.get("username") or "Unbekannt"),
            "display_name": str(user.get("display_name") or user.get("username") or "Unbekannt"),
            "avatar_url": user.get("avatar"),
            "last_seen_at": now,
            "auth_user_id": user.get("auth_user_id") or None,
            "is_owner": _is_mbl(user),
        }
        if previous:
            if is_login:
                payload["last_login_at"] = now
                payload["login_count"] = int(previous[0].get("login_count") or 0) + 1
        else:
            payload.update({
                "first_seen_at": now,
                "last_login_at": now,
                "login_count": 1 if is_login else 0,
            })
        service_sb("dashboard_users").upsert(payload, on_conflict="discord_id").execute()
        return True
    except Exception as exc:
        log.warning("[identity] Dashboard-User konnte nicht gespeichert werden: %s", exc)
        return False


def _create_dashboard_session(user: dict, auth_session=None) -> str | None:
    """Create a revocable server-side session and return its opaque UUID."""
    uid = str(user.get("id") or "")
    if not uid:
        return None
    session_id = str(uuid.uuid4())
    now = _utc_now()
    try:
        payload = {
            "id": session_id,
            "discord_id": uid,
            "supabase_user_id": user.get("auth_user_id") or None,
            "created_at": now.isoformat(),
            "last_seen_at": now.isoformat(),
            "expires_at": (now + app.config["PERMANENT_SESSION_LIFETIME"]).isoformat(),
        }
        if auth_session is not None:
            payload.update(_supabase_session_fields(auth_session))
        service_sb("dashboard_sessions").insert(payload).execute()
        return session_id
    except Exception as exc:
        log.warning("[identity] Dashboard-Session konnte nicht gespeichert werden: %s", exc)
        return None


def _dashboard_session_is_active(session_id: str, user_id: str) -> bool | None:
    """Return None on an unavailable store so an outage does not log out staff."""
    if not session_id or not user_id:
        return False
    try:
        rows = service_sb("dashboard_sessions").select(
            "discord_id,expires_at,revoked_at"
        ).eq("id", session_id).limit(1).execute().data or []
        if not rows:
            return False
        record = rows[0]
        if str(record.get("discord_id")) != str(user_id) or record.get("revoked_at"):
            return False
        expires_at = str(record.get("expires_at") or "")
        return bool(expires_at and datetime.fromisoformat(expires_at.replace("Z", "+00:00")) > _utc_now())
    except Exception as exc:
        log.warning("[identity] Dashboard-Session konnte nicht geprüft werden: %s", exc)
        return None


class DashboardRlsTokenUnavailable(RuntimeError):
    """The server cannot currently recover a valid user JWT for RLS.

    This is deliberately distinct from a revoked or unknown dashboard session.
    A lost Fernet key, a temporary Auth outage, or a token-refresh race must
    never silently revoke the user's server-side session and force a login
    loop. Callers return a fail-closed 503 instead.
    """


def _rls_access_token_for_session(session_id: str, user: dict) -> str | None:
    """Load or refresh an encrypted Supabase Auth token for this browser."""
    if not user.get("auth_user_id"):
        return None
    try:
        rows = service_sb("dashboard_sessions").select(
            "discord_id,supabase_user_id,supabase_access_token,supabase_refresh_token,"
            "supabase_access_token_expires_at,revoked_at,expires_at"
        ).eq("id", session_id).limit(1).execute().data or []
        if not rows:
            return None
        record = rows[0]
        if (
            record.get("revoked_at")
            or str(record.get("discord_id")) != str(user.get("id"))
            or str(record.get("supabase_user_id")) != str(user.get("auth_user_id"))
        ):
            return None

        access_token = _decrypt_session_token(record.get("supabase_access_token"))
        if not access_token:
            # The database session is still valid and its encrypted access
            # token has not expired. A failure here points to an encryption
            # key mismatch between web instances/deployments, not a user
            # logout. Preserve the browser session and fail closed instead.
            raise DashboardRlsTokenUnavailable("Gespeichertes Access-Token ist nicht entschlüsselbar.")
        expires_raw = record.get("supabase_access_token_expires_at")
        if expires_raw:
            expires = datetime.fromisoformat(str(expires_raw).replace("Z", "+00:00"))
            if expires > _utc_now() + timedelta(seconds=90):
                return access_token

        refresh_token = _decrypt_session_token(record.get("supabase_refresh_token"))
        if not refresh_token:
            raise DashboardRlsTokenUnavailable("Gespeichertes Refresh-Token ist nicht entschlüsselbar.")
        refreshed = _new_public_auth_client().auth.refresh_session(refresh_token)
        if not refreshed.session:
            raise DashboardRlsTokenUnavailable("Supabase hat beim Erneuern keine Sitzung zurückgegeben.")
        service_sb("dashboard_sessions").update(
            _supabase_session_fields(refreshed.session)
        ).eq("id", session_id).execute()
        return refreshed.session.access_token
    except DashboardRlsTokenUnavailable:
        raise
    except Exception as exc:
        log.warning("[auth] Supabase-Auth-Sitzung konnte nicht erneuert werden: %s", exc)
        raise DashboardRlsTokenUnavailable("Supabase-Auth-Sitzung konnte nicht erneuert werden.") from exc


def _touch_dashboard_session(session_id: str, user_id: str) -> None:
    """Refresh the server-side expiry at most once per 15 minutes per browser."""
    now = _utc_now()
    try:
        service_sb("dashboard_sessions").update({
            "last_seen_at": now.isoformat(),
            "expires_at": (now + app.config["PERMANENT_SESSION_LIFETIME"]).isoformat(),
        }).eq("id", session_id).eq("discord_id", user_id).execute()
        service_sb("dashboard_users").update({"last_seen_at": now.isoformat()}).eq(
            "discord_id", user_id
        ).execute()
    except Exception as exc:
        log.warning("[identity] Dashboard-Session konnte nicht aktualisiert werden: %s", exc)


def _revoke_dashboard_session(session_id: str | None) -> None:
    if not session_id:
        return
    try:
        service_sb("dashboard_sessions").update({"revoked_at": _utc_now().isoformat()}).eq(
            "id", session_id
        ).execute()
    except Exception as exc:
        log.warning("[identity] Dashboard-Session konnte nicht widerrufen werden: %s", exc)


def _dashboard_population() -> dict[str, int] | None:
    """Small, MBL-only estimate for the number of persistent dashboard users."""
    try:
        users = service_sb("dashboard_users").select("discord_id", count="exact").limit(1).execute()
        sessions = service_sb("dashboard_sessions").select("id", count="exact").is_(
            "revoked_at", "null"
        ).gt("expires_at", _utc_now().isoformat()).limit(1).execute()
        return {
            "known_users": int(getattr(users, "count", 0) or 0),
            "active_sessions": int(getattr(sessions, "count", 0) or 0),
        }
    except Exception as exc:
        log.warning("[identity] Dashboard-Statistik nicht verfügbar: %s", exc)
        return None

# ══════════════════════════════════════════════════════════════════════════════
# Thread-safe Caches
# ══════════════════════════════════════════════════════════════════════════════

# [FIX CRITICAL] RLock um Dict-Corruption bei concurrent writes zu verhindern
_cache_lock    = threading.RLock()
_member_cache: dict[str, dict] = {}
_guild_cache:  dict[str, dict] = {}
_perm_cache:   dict[str, dict] = {}
# Responses which are safe to reuse between dashboard requests.  Keeping this
# separate from the view-level caches means setup routes also benefit from it.
_discord_response_cache: dict[str, dict] = {}
_MISS = object()

def _cget(store: dict, key: str, ttl: int):
    with _cache_lock:
        e = store.get(key)
        if e is not None and time.time() - e["ts"] < ttl:
            return e["data"]
    return _MISS

def _cset(store: dict, key: str, data):
    with _cache_lock:
        store[key] = {"data": data, "ts": time.time()}
    return data

# ══════════════════════════════════════════════════════════════════════════════
# HTTP Helpers
# ══════════════════════════════════════════════════════════════════════════════

_http = requests.Session()

# Dashboard requests are handled by several Flask threads while Discord applies
# a rate limit to the bot token as a whole.  Serialising the comparatively rare
# cache misses prevents a burst of otherwise independent page requests from
# immediately producing several 429 responses.  Identical in-flight requests
# share their result rather than issuing duplicate REST calls.
_discord_rest_lock = threading.RLock()
_discord_inflight_lock = threading.RLock()
_discord_inflight: dict[str, dict] = {}
_discord_rate_limit_until = 0.0
_DISCORD_MAX_RETRIES = 3


def _discord_cache_ttl(path: str) -> int:
    """Return a TTL only for stable Discord resources.

    Search results and collection endpoints stay uncached because their output
    is request-specific or paginated.  Guild, role and individual member data
    change infrequently and are used repeatedly by the dashboard.
    """
    route = path.partition("?")[0]
    parts = route.strip("/").split("/")
    if route == "/users/@me":
        return GUILD_CACHE_TTL
    if route == "/users/@me/guilds":
        return GUILD_CACHE_TTL
    if len(parts) == 2 and parts[0] == "guilds":
        return GUILD_CACHE_TTL
    if len(parts) == 3 and parts[0] == "guilds" and parts[2] == "roles":
        return GUILD_CACHE_TTL
    if len(parts) == 4 and parts[0] == "guilds" and parts[2] == "members":
        return MEMBER_CACHE_TTL
    return 0


def _discord_retry_after(response: requests.Response) -> float:
    """Read Discord's retry delay defensively, including proxy responses."""
    try:
        value = (response.json() or {}).get("retry_after")
    except (ValueError, requests.JSONDecodeError):
        value = None
    if value is None:
        value = response.headers.get("Retry-After", 1.0)
    try:
        # A small safety margin avoids hitting the same bucket at its boundary.
        return max(0.05, float(value) + 0.05)
    except (TypeError, ValueError):
        return 1.0


def _perform_discord_get(path: str):
    """Execute one bot request while honouring a token-wide 429 cooldown."""
    global _discord_rate_limit_until

    with _discord_rest_lock:
        response = None
        for attempt in range(_DISCORD_MAX_RETRIES):
            remaining = _discord_rate_limit_until - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)

            response = _http.get(
                f"{DISCORD_API}{path}",
                headers={"Authorization": f"Bot {BOT_TOKEN}"},
                timeout=5,
            )
            if response.status_code != 429:
                return response

            wait = _discord_retry_after(response)
            _discord_rate_limit_until = time.monotonic() + wait
            log.warning(
                "[bot_get] Rate Limited – warte %.3fs für %s (Versuch %s/%s)",
                wait,
                path,
                attempt + 1,
                _DISCORD_MAX_RETRIES,
            )
        return response

def _bot_get(path: str) -> dict | list | None:
    if not BOT_TOKEN:
        log.warning(f"[bot_get] BOT_TOKEN fehlt – überspringe {path}")
        return None

    ttl = _discord_cache_ttl(path)
    if ttl:
        hit = _cget(_discord_response_cache, path, ttl)
        if hit is not _MISS:
            return hit

    # Only one thread should fetch a particular Discord resource at a time.
    # Followers reuse the leader's response (also when it was a 404) so page
    # reloads cannot cause a thundering herd after a cache expiry.
    with _discord_inflight_lock:
        request_state = _discord_inflight.get(path)
        if request_state is None:
            request_state = {"event": threading.Event(), "result": _MISS}
            _discord_inflight[path] = request_state
            is_leader = True
        else:
            is_leader = False

    if not is_leader:
        request_state["event"].wait(timeout=15)
        result = request_state["result"]
        return None if result is _MISS else result

    try:
        r = _perform_discord_get(path)
        data: dict | list | None = None
        if r.status_code == 404:
            # A member 404 means that *member* may have left; it must never
            # invalidate the whole guild.  Guild metadata is negatively cached
            # by _cached_guild(), where a guild-specific 404 is unambiguous.
            data = None
        elif not r.ok:
            log.warning(f"[bot_get] {path} -> {r.status_code}: {r.text[:200]}")
        else:
            data = r.json()

        if ttl and (r.ok or r.status_code == 404):
            _cset(_discord_response_cache, path, data)
        request_state["result"] = data
        return data
    except Exception as e:
        log.error(f"[bot_get] {path} -> Exception: {e}")
        request_state["result"] = None
        return None
    finally:
        with _discord_inflight_lock:
            _discord_inflight.pop(path, None)
            request_state["event"].set()

def _discord_post(path: str, data: dict) -> dict | None:
    try:
        r = _http.post(f"{DISCORD_API}{path}", data=data, timeout=8)
        return r.json() if r.ok else None
    except Exception:
        return None

def _bearer_get(path: str, token: str) -> dict | list | None:
    try:
        r = _http.get(f"{DISCORD_API}{path}",
                      headers={"Authorization": f"Bearer {token}"}, timeout=8)
        return r.json() if r.ok else None
    except Exception:
        return None

# ══════════════════════════════════════════════════════════════════════════════
# Discord Daten-Helpers
# ══════════════════════════════════════════════════════════════════════════════

def _guild_icon_url(guild: dict | None) -> str | None:
    if not guild:
        return None
    # discord.py's gateway cache already exposes the final CDN URL.  Prefer it
    # over reconstructing one, because it also handles animated/custom assets.
    if guild.get("icon_url"):
        return str(guild["icon_url"])
    icon, gid = guild.get("icon"), guild.get("id")
    if icon and gid:
        ext = "gif" if icon.startswith("a_") else "png"
        return f"https://cdn.discordapp.com/icons/{gid}/{icon}.{ext}?size=64"
    return None

def _member_name(member: dict | None, fallback: str = "Unbekannt") -> str:
    if not member:
        return fallback
    if member.get("nick"):
        return member["nick"]
    u = member.get("user", {})
    return u.get("global_name") or u.get("username") or fallback

def _member_avatar(member: dict | None, uid: str = "") -> str | None:
    if not member:
        return None
    u   = member.get("user", {})
    id_ = u.get("id") or uid
    av  = u.get("avatar")
    if av and id_ and id_.isdigit():
        return f"https://cdn.discordapp.com/avatars/{id_}/{av}.png?size=64"
    return None

_invalid_guilds: set[str] = set()


def _runtime_guilds() -> dict[str, dict]:
    """Return guild metadata from discord.py's gateway cache when available.

    This is the authoritative source while the bot is running and removes the
    former dependency on the OAuth-only `/users/@me/guilds` endpoint for bot
    tokens.  REST remains a fallback for standalone Flask usage.
    """
    bot = get_bot_instance()
    if bot is None:
        return {}
    result: dict[str, dict] = {}
    try:
        for guild in getattr(bot, "guilds", ()) or ():
            guild_id = str(getattr(guild, "id", "") or "")
            if not guild_id:
                continue
            asset = getattr(guild, "icon", None)
            icon_url = str(getattr(asset, "url", "") or "")
            result[guild_id] = {
                "id": guild_id,
                "name": str(getattr(guild, "name", "") or guild_id),
                "icon_url": icon_url or None,
            }
    except Exception as exc:
        log.warning("[guild] Discord-Gateway-Cache nicht lesbar: %s", exc)
    return result

def _cached_member(guild_id: str, user_id: str) -> dict | None:
    # Überspringe Guilds die wir wissen dass sie nicht existieren
    if guild_id in _invalid_guilds:
        return None
    key = f"{guild_id}:{user_id}"
    hit = _cget(_member_cache, key, MEMBER_CACHE_TTL)
    if hit is not _MISS:
        return hit
    try:
        data = _bot_get(f"/guilds/{guild_id}/members/{user_id}")
        return _cset(_member_cache, key, data)
    except Exception as e:
        log.error(f"[member] Fehler beim Laden von Member {user_id} auf Guild {guild_id}: {e}")
        return _cset(_member_cache, key, None)

def _cached_guild(guild_id: str) -> dict | None:
    # The live gateway cache has fresher names and icon URLs than a REST result.
    runtime_guild = _runtime_guilds().get(str(guild_id))
    if runtime_guild:
        return _cset(_guild_cache, guild_id, runtime_guild)

    # Überspringe Guilds die wir wissen dass sie nicht existieren
    if guild_id in _invalid_guilds:
        return None
    hit = _cget(_guild_cache, guild_id, GUILD_CACHE_TTL)
    if hit is not _MISS:
        return hit
    try:
        # Go through _bot_get so this request shares the token-wide cooldown,
        # in-flight coalescing and REST response cache with every other route.
        data = _bot_get(f"/guilds/{guild_id}")
        return _cset(_guild_cache, guild_id, data)
    except Exception as e:
        log.error(f"[guild] Fehler beim Laden von Guild {guild_id}: {e}")
        return None

# ══════════════════════════════════════════════════════════════════════════════
# Daten-Parsing
# ══════════════════════════════════════════════════════════════════════════════

def _parse_role_ids(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(r).strip() for r in raw if str(r).strip()]
    s = str(raw).strip()
    return [r.strip() for r in s.split(",") if r.strip()] if s else []

def _parse_added_users(raw) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(u).strip() for u in raw if u]
    return []

# ══════════════════════════════════════════════════════════════════════════════
# DB: Konfigurierte Server laden (gecacht)
# ══════════════════════════════════════════════════════════════════════════════

def _load_all_server_ids() -> list[str]:
    hit = _cget(_perm_cache, "all_server_ids", PERM_CACHE_TTL)
    if hit is not _MISS:
        return hit
    ids: set[str] = set()

    # 1. The running discord.py bot is the primary source.  It exposes every
    # guild the bot joined, including its current name/icon, without a second
    # API request or OAuth-specific endpoint.
    bot_guild_ids = set()
    runtime_guilds = _runtime_guilds()
    for guild_id, guild in runtime_guilds.items():
        bot_guild_ids.add(guild_id)
        ids.add(guild_id)
        _cset(_guild_cache, guild_id, guild)

    # 2. REST fallback only while the bot gateway is unavailable.  Calling the
    # endpoint after the gateway already supplied its guilds was the largest
    # source of avoidable dashboard traffic and 429 responses.
    # Discord may reject this endpoint for a bot token, so it is deliberately
    # not the only source of truth.
    if not runtime_guilds and BOT_TOKEN:
        try:
            guilds = _bot_get("/users/@me/guilds")
            if isinstance(guilds, list):
                for g in guilds:
                    gid = g.get("id")
                    if gid:
                        bot_guild_ids.add(gid)
                        ids.add(gid)
                log.info(f"[db] Bot ist auf {len(bot_guild_ids)} Guilds (Gateway/Discord API)")
            else:
                log.warning(f"[db] Bot-Guilds API lieferte keine Liste: {type(guilds)}")
        except Exception as e:
            log.error(f"[db] Bot-Guilds laden fehlgeschlagen: {e}")
    elif not BOT_TOKEN:
        log.warning("[db] BOT_TOKEN fehlt – kann Guilds nicht von Discord laden")

    # 2. DB-Tabellen durchsuchen – aber nur Server die der Bot kennt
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
            for row in (service_sb(table).select("server_id").execute().data or []):
                sid = row.get("server_id")
                if sid:
                    db_ids.add(sid)
        except Exception:
            pass
    for table in guild_id_tables:
        try:
            for row in (service_sb(table).select("guild_id").execute().data or []):
                gid = row.get("guild_id")
                if gid:
                    db_ids.add(gid)
        except Exception:
            pass

    # Nur Server hinzufügen die der Bot auch tatsächlich kennt
    unknown_servers = db_ids - bot_guild_ids
    if unknown_servers:
        log.warning(f"[db] {len(unknown_servers)} Server in DB aber Bot ist nicht drauf: {unknown_servers}")
    ids.update(db_ids)  # Trotzdem alle hinzufügen (MBL braucht sie für Setup)

    result = sorted(ids)
    log.info(f"[db] Gesamt {len(result)} Server-IDs gefunden ({len(bot_guild_ids)} vom Bot, {len(db_ids)} aus DB)")
    return _cset(_perm_cache, "all_server_ids", result)

# ══════════════════════════════════════════════════════════════════════════════
# DB: Berechtigungen pro Server laden (gecacht)
# ══════════════════════════════════════════════════════════════════════════════

def _load_ticket_server_perms(server_id: str) -> dict:
    key = f"tsp:{server_id}"
    hit = _cget(_perm_cache, key, PERM_CACHE_TTL)
    if hit is not _MISS:
        return hit
    try:
        row  = service_sb("ticket_servers").select("web_admin_role_ids").eq("server_id", server_id).execute()
        data = row.data[0] if row.data else {}
        result = {"web_admin_role_ids": _parse_role_ids(data.get("web_admin_role_ids"))}
    except Exception as e:
        log.error(f"[db] ticket_server_perms({server_id}): {e}")
        result = {"web_admin_role_ids": []}
    return _cset(_perm_cache, key, result)

def _load_module_staff_map(server_id: str) -> dict[str, list[str]]:
    key = f"msm:{server_id}"
    hit = _cget(_perm_cache, key, PERM_CACHE_TTL)
    if hit is not _MISS:
        return hit
    try:
        mods   = service_sb("ticket_modules").select("id,name").eq("server_id", server_id).execute().data or []
        result = {}
        for mod in mods:
            roles = service_sb("ticket_module_roles").select("role_id").eq("module_id", mod["id"]).execute().data or []
            result[mod["name"]] = [r["role_id"] for r in roles]
    except Exception as e:
        log.error(f"[db] module_staff_map({server_id}): {e}")
        result = {}
    return _cset(_perm_cache, key, result)

def _load_app_server_perms(server_id: str) -> dict:
    key = f"asp:{server_id}"
    hit = _cget(_perm_cache, key, PERM_CACHE_TTL)
    if hit is not _MISS:
        return hit
    try:
        row  = service_sb("application_servers").select("web_admin_role_ids,staff_role_ids").eq("server_id", server_id).execute()
        data = row.data[0] if row.data else {}
        result = {
            "web_admin_role_ids": _parse_role_ids(data.get("web_admin_role_ids")),
            "staff_role_ids":     _parse_role_ids(data.get("staff_role_ids")),
        }
    except Exception as e:
        log.error(f"[db] app_server_perms({server_id}): {e}")
        result = {"web_admin_role_ids": [], "staff_role_ids": []}
    return _cset(_perm_cache, key, result)

# ══════════════════════════════════════════════════════════════════════════════
# Session-Rollen
# ══════════════════════════════════════════════════════════════════════════════

def _get_user_roles_for_server(user: dict, server_id: str) -> set[str]:
    server_roles = user.get("server_roles") or {}
    roles = server_roles.get(server_id, [])
    return {str(r).strip() for r in roles if r}

def _is_mbl(user: dict) -> bool:
    return bool(MBL_ID and str(user.get("id", "")) == MBL_ID)


def _dashboard_admin(user: dict, server_id: str) -> bool:
    if not server_id:
        return False
    key = (str(user.get("id") or ""), str(server_id))
    cache = None
    if has_request_context():
        cache = g.setdefault("dashboard_admin_checks", {})
        if key in cache:
            return cache[key]
    from .ticket_setup_routes import _discord_admin_on_server
    result = bool(_discord_admin_on_server(user, server_id, _bot_get, _cached_guild, _is_mbl))
    if cache is not None:
        cache[key] = result
    return result


def _web_permission(user: dict, server_id: str, permission: str) -> bool:
    from bot.core.role_permissions import role_grants
    if _is_mbl(user):
        return True
    if not server_id or server_id not in (user.get("server_roles") or {}):
        return False
    return role_grants(server_id, _get_user_roles_for_server(user, server_id), "web." + permission)


def _can_add_moderation_note(user: dict, server_id: str) -> bool:
    if _dashboard_admin(user, server_id) or _web_permission(user, server_id, "moderation.notes"):
        return True
    roles = _get_user_roles_for_server(user, server_id)
    return bool(roles & (set(_load_ticket_server_perms(server_id)["web_admin_role_ids"])
                         | set(_load_app_server_perms(server_id)["web_admin_role_ids"])))


def _dashboard_client(user: dict, server_id: str):
    """Use backend reads for delegated operations after application-level checks.

    The existing RLS rank is deliberately not elevated for a narrow grant.
    Callers must still scope every query to the server and check row visibility.
    """
    permissions = ("tickets.view", "tickets.manage", "applications.view",
                   "applications.manage", "moderation.view", "moderation.notes")
    if _dashboard_admin(user, server_id) or any(_web_permission(user, server_id, p) for p in permissions):
        return get_service_supabase()
    return None


def dashboard_sb(table: str, server_id: str):
    client = _dashboard_client(session["user"], server_id)
    return client.table(table) if client is not None else sb(table)

# ══════════════════════════════════════════════════════════════════════════════
# Login-Ablauf
# ══════════════════════════════════════════════════════════════════════════════

def _build_server_roles(uid: str) -> dict[str, list[str]]:
    db_server_ids = _load_all_server_ids()
    result: dict[str, list[str]] = {}

    # MBL hat automatisch Zugriff auf ALLE Server
    if MBL_ID and str(uid) == MBL_ID:
        log.info(f"[auth] MBL erkannt – gebe Zugriff auf alle {len(db_server_ids)} Server")
        for sid in db_server_ids:
            result[sid] = ["MBL_FULL_ACCESS"]
        return result

    if not BOT_TOKEN:
        log.warning("[auth] BOT_TOKEN fehlt — keine Rollen ladbar")
        return result

    for sid in db_server_ids:
        try:
            # Zuerst prüfen ob der Bot auf dem Server ist
            guild = _cached_guild(sid)
            if guild is None:
                log.debug(f"[auth] Überspringe Server {sid} – Bot ist nicht auf diesem Server")
                continue
            # Reuse the member cache for login, role refresh and setup-page
            # authorization instead of requesting the same member repeatedly.
            member = _cached_member(sid, uid)
            if member and isinstance(member.get("roles"), list):
                roles = [str(r) for r in member["roles"]]
                result[sid] = roles
            else:
                log.debug(f"[auth] User {uid} nicht auf Server {sid} oder keine Member-Daten")
        except Exception as e:
            log.error(f"[auth] Fehler beim Laden der Member-Daten für Server {sid}: {e}")

    log.info(f"[auth] User {uid} ist auf {len(result)}/{len(db_server_ids)} konfigurierten Servern")
    return result


def _user_has_dashboard_access(uid: str, server_roles: dict[str, list[str]]) -> bool:
    if _is_mbl({"id": uid}):
        return True

    for sid, roles in server_roles.items():
        role_set = {str(r) for r in roles}
        if _dashboard_admin({"id": uid}, sid):
            return True
        try:
            from bot.core.role_permissions import load_role_permissions
            grants = load_role_permissions(sid)
            if any(grants.get(r) for r in role_set | {sid}):
                return True
        except Exception:
            pass
        if not role_set:
            continue

        t_perms = _load_ticket_server_perms(sid)
        if role_set & set(t_perms["web_admin_role_ids"]):
            return True

        staff_map = _load_module_staff_map(sid)
        for role_list in staff_map.values():
            if role_set & set(role_list):
                return True

        a_perms = _load_app_server_perms(sid)
        if role_set & set(a_perms["web_admin_role_ids"]):
            return True
        if role_set & set(a_perms["staff_role_ids"]):
            return True

    try:
        if service_sb("tickets").select("ticket_id").eq("creator_id", uid).limit(1).execute().data:
            return True
    except Exception as e:
        log.error(f"[auth] Ticket-check: {e}")

    try:
        if service_sb("applications").select("app_id").eq("creator_id", uid).limit(1).execute().data:
            return True
    except Exception as e:
        log.error(f"[auth] Application-check: {e}")

    try:
        # [FIX MEDIUM] NULL-Check vor .contains() um unerwartete Ergebnisse zu vermeiden
        if (service_sb("tickets").select("ticket_id")
                .not_.is_("added_users", "null")
                .contains("added_users", [uid])
                .limit(1)
                .execute().data):
            return True
    except Exception as e:
        log.error(f"[auth] added_users-check: {e}")

    log.warning(f"[auth] DENY: {uid} hat keinen Zugriff")
    return False

# ══════════════════════════════════════════════════════════════════════════════
# Berechtigungsprüfungen pro Server
# ══════════════════════════════════════════════════════════════════════════════

def can_see_ticket(user: dict, ticket: dict, server_id: str) -> bool:
    if _is_mbl(user) or _dashboard_admin(user, server_id) or _web_permission(user, server_id, "tickets.view") or _web_permission(user, server_id, "tickets.manage"):
        return True

    roles = _get_user_roles_for_server(user, server_id)
    uid   = user.get("id", "")
    tid   = ticket.get("ticket_id") or ticket.get("id", "?")

    t_perms       = _load_ticket_server_perms(server_id)
    web_admin_ids = set(t_perms["web_admin_role_ids"])
    if web_admin_ids and roles & web_admin_ids:
        return True

    module_name  = ticket.get("module", "")
    staff_map    = _load_module_staff_map(server_id)
    module_staff = set(staff_map.get(module_name, []))
    if module_staff and roles & module_staff:
        return True

    if uid and str(ticket.get("creator_id", "")) == uid:
        return True

    if uid and uid in _parse_added_users(ticket.get("added_users")):
        return True

    return False


def can_see_application(user: dict, app: dict, server_id: str) -> bool:
    if _is_mbl(user) or _dashboard_admin(user, server_id) or _web_permission(user, server_id, "applications.view") or _web_permission(user, server_id, "applications.manage"):
        return True

    roles = _get_user_roles_for_server(user, server_id)
    uid   = user.get("id", "")

    a_perms = _load_app_server_perms(server_id)

    web_admin_ids = set(a_perms["web_admin_role_ids"])
    if web_admin_ids and roles & web_admin_ids:
        return True

    staff_ids = set(a_perms["staff_role_ids"])
    if staff_ids and roles & staff_ids:
        return True

    if uid and str(app.get("creator_id", "")) == uid:
        return True

    return False


def can_see_moderation(user: dict, server_id: str) -> bool:
    """Moderations- und Auditdaten sind ausschließlich für Web-Admins sichtbar."""
    if (_is_mbl(user) or _dashboard_admin(user, server_id)
            or _web_permission(user, server_id, "moderation.view")
            or _web_permission(user, server_id, "moderation.notes")):
        return True
    roles = _get_user_roles_for_server(user, server_id)
    if not roles:
        return False
    ticket_admins = set(_load_ticket_server_perms(server_id)["web_admin_role_ids"])
    app_admins = set(_load_app_server_perms(server_id)["web_admin_role_ids"])
    return bool(roles & (ticket_admins | app_admins))


def can_manage_ticket(user: dict, ticket: dict, server_id: str) -> bool:
    if _is_mbl(user) or _dashboard_admin(user, server_id) or _web_permission(user, server_id, "tickets.manage"):
        return True
    roles = _get_user_roles_for_server(user, server_id)
    if not roles:
        return False
    ticket_perms = _load_ticket_server_perms(server_id)
    if roles & set(ticket_perms["web_admin_role_ids"]):
        return True
    module_roles = set(_load_module_staff_map(server_id).get(str(ticket.get("module") or ""), []))
    return bool(roles & module_roles)


def can_manage_application(user: dict, server_id: str) -> bool:
    if _is_mbl(user) or _dashboard_admin(user, server_id) or _web_permission(user, server_id, "applications.manage"):
        return True
    roles = _get_user_roles_for_server(user, server_id)
    perms = _load_app_server_perms(server_id)
    return bool(roles & (set(perms["web_admin_role_ids"]) | set(perms["staff_role_ids"])))


def has_moderation_access(user: dict) -> bool:
    return any(can_see_moderation(user, sid) for sid in _load_all_server_ids())


@app.context_processor
def dashboard_sidebar_context():
    """Use the same navigation permissions on every authenticated page."""
    user = session.get("user")
    if not user:
        return {}
    owner = _is_mbl(user)
    return {
        "nav_user": user,
        "nav_is_mbl": owner,
        "nav_moderation_access": owner or has_moderation_access(user),
    }


def _dashboard_access_rank(user: dict, server_id: str) -> int:
    """Mirror Discord-role access into the compact RLS access directory."""
    if _is_mbl(user):
        return 3
    if _dashboard_admin(user, server_id):
        return 2
    roles = _get_user_roles_for_server(user, server_id)
    if not roles:
        return 0
    ticket_perms = _load_ticket_server_perms(server_id)
    app_perms = _load_app_server_perms(server_id)
    if roles & (set(ticket_perms["web_admin_role_ids"]) | set(app_perms["web_admin_role_ids"])):
        return 2
    if roles & set(app_perms["staff_role_ids"]):
        return 1
    for staff_role_ids in _load_module_staff_map(server_id).values():
        if roles & set(staff_role_ids):
            return 1
    return 0


def _sync_dashboard_server_access(user: dict) -> bool:
    """Provision RLS membership rows after a verified Discord role refresh."""
    auth_user_id = user.get("auth_user_id")
    if not auth_user_id:
        return False
    try:
        server_ids = set((user.get("server_roles") or {}).keys())
        if _is_mbl(user):
            server_ids.update(_load_all_server_ids())
        service_sb("dashboard_server_access").delete().eq(
            "auth_user_id", auth_user_id
        ).execute()
        rows = [
            {
                "auth_user_id": auth_user_id,
                "server_id": server_id,
                "role_rank": _dashboard_access_rank(user, server_id),
            }
            for server_id in sorted(server_ids)
        ]
        if rows:
            service_sb("dashboard_server_access").insert(rows).execute()
        return True
    except Exception as exc:
        log.warning("[rls] Serverzugriffe konnten nicht synchronisiert werden: %s", exc)
        return False

# ══════════════════════════════════════════════════════════════════════════════
# Auth Decorator
# ══════════════════════════════════════════════════════════════════════════════

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user" not in session:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Unauthorized"}), 401
            # [FIX CRITICAL] Nur same-origin URLs in session["next"] speichern
            next_url = request.url
            parsed = url_parse(next_url)
            if parsed.netloc == "" or parsed.netloc == url_parse(WEB_BASE_URL).netloc:
                session["next"] = next_url
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

# ══════════════════════════════════════════════════════════════════════════════
# Rollen automatisch frisch halten
# ══════════════════════════════════════════════════════════════════════════════

@app.before_request
def ensure_fresh_roles():
    if "user" not in session:
        return

    user         = session["user"]
    uid          = user.get("id", "")
    roles_loaded = user.get("_roles_loaded_at", 0)
    roles_empty  = not user.get("server_roles")
    roles_stale  = (time.time() - roles_loaded) > ROLES_REFRESH

    if not uid:
        return
    # MBL: Immer Rollen laden (auch ohne BOT_TOKEN)
    is_mbl = _is_mbl(user)
    if not is_mbl and not BOT_TOKEN:
        return
    if not (roles_empty or roles_stale):
        return

    with _cache_lock:
        old_server_roles = user.get("server_roles") or {}
        for sid in old_server_roles:
            _member_cache.pop(f"{sid}:{uid}", None)

    new_server_roles = _build_server_roles(uid)

    session["user"] = {
        **user,
        "server_roles":     new_server_roles,
        "_roles_loaded_at": time.time(),
    }
    _sync_dashboard_server_access(session["user"])
    session.modified = True

# ══════════════════════════════════════════════════════════════════════════════
# Login / OAuth
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/favicon.ico")
def favicon():
    """Serve the site icon at the browser's conventional root URL."""
    return send_from_directory(app.static_folder, "favicon.ico", mimetype="image/x-icon")


@app.route("/")
def index():
    server_ids = _load_all_server_ids()
    guild = _cached_guild(server_ids[0]) if server_ids else None
    return render_template("index.html",
        user=session.get("user"),
        guild=guild,
        guild_icon=_guild_icon_url(guild),
    )

@app.route("/login")
def login():
    if "user" in session:
        return redirect(url_for("dashboard"))
    if DASHBOARD_AUTH_MODE == "supabase":
        if not SUPABASE_PUBLIC_KEY or not _DASHBOARD_TOKEN_ENCRYPTION_KEY:
            return render_template(
                "login.html",
                error="Supabase Auth ist nicht vollständig konfiguriert.",
                oauth_url=None,
            )
        try:
            auth_client = _new_public_auth_client()
            oauth = auth_client.auth.sign_in_with_oauth({
                "provider": "discord",
                "options": {"redirect_to": f"{WEB_BASE_URL}/auth/callback", "scopes": "identify"},
            })
            verifier = auth_client.auth._storage.get_item(
                f"{auth_client.auth._storage_key}-code-verifier"
            )
            if not verifier:
                raise RuntimeError("PKCE-Verifier wurde nicht erstellt.")
            session["supabase_pkce_verifier"] = verifier
            session["dashboard_auth_flow"] = "supabase"
            return render_template("login.html", oauth_url=oauth.url, error=None)
        except Exception as exc:
            log.error("[auth] Supabase-OAuth konnte nicht gestartet werden: %s", exc)
            return render_template("login.html", error="Anmeldung konnte nicht gestartet werden.", oauth_url=None)

    if not CLIENT_ID or not CLIENT_SECRET:
        return render_template("login.html", error="Konfigurationsfehler.", oauth_url=None)
    state = secrets.token_urlsafe(16)
    session["oauth_state"] = state
    params = urlencode({
        "client_id":     CLIENT_ID,
        "redirect_uri":  f"{WEB_BASE_URL}/auth/callback",
        "response_type": "code",
        "scope":         "identify",
        "state":         state,
    })
    return render_template("login.html",
        oauth_url=f"https://discord.com/oauth2/authorize?{params}", error=None)

@app.route("/auth/callback")
def auth_callback():
    if session.get("dashboard_auth_flow") == "supabase":
        return _supabase_auth_callback()
    state = request.args.get("state", "")
    if state != session.pop("oauth_state", ""):
        return render_template("login.html", error="Ungültiger State.", oauth_url=None)
    if "error" in request.args:
        return render_template("login.html",
            error=request.args.get("error_description", "Zugriff verweigert."), oauth_url=None)
    code = request.args.get("code", "")
    if not code:
        return render_template("login.html", error="Kein Code erhalten.", oauth_url=None)

    tok = _discord_post("/oauth2/token", {
        "client_id":     CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "grant_type":    "authorization_code",
        "code":          code,
        "redirect_uri":  f"{WEB_BASE_URL}/auth/callback",
    })
    if not tok or "access_token" not in tok:
        return render_template("login.html", error="Token-Austausch fehlgeschlagen.", oauth_url=None)

    discord_user = _bearer_get("/users/@me", tok["access_token"])
    if not discord_user or "id" not in discord_user:
        return render_template("login.html", error="Profil konnte nicht geladen werden.", oauth_url=None)

    return _complete_dashboard_login(discord_user)


def _supabase_auth_callback():
    """Finish Discord OAuth through Supabase and retain its user JWT server-side."""
    if "error" in request.args:
        session.pop("dashboard_auth_flow", None)
        session.pop("supabase_pkce_verifier", None)
        return render_template(
            "login.html",
            error=request.args.get("error_description", "Zugriff verweigert."),
            oauth_url=None,
        )
    code = request.args.get("code", "")
    verifier = session.pop("supabase_pkce_verifier", "")
    session.pop("dashboard_auth_flow", None)
    if not code or not verifier:
        return render_template("login.html", error="Ungültige oder abgelaufene Anmeldung.", oauth_url=None)
    try:
        auth_client = _new_public_auth_client()
        auth_response = auth_client.auth.exchange_code_for_session({
            "auth_code": code,
            "code_verifier": verifier,
        })
        auth_session = auth_response.session
        if not auth_session:
            raise RuntimeError("Supabase hat keine Sitzung zurückgegeben.")
        user_response = auth_client.auth.get_user(auth_session.access_token)
        auth_user = getattr(user_response, "user", None)
        discord_user = _discord_identity_from_supabase_user(auth_user)
        if not discord_user:
            raise RuntimeError("Discord-Identität fehlt in der Supabase-Sitzung.")
        return _complete_dashboard_login(
            discord_user,
            auth_user_id=str(getattr(auth_user, "id", "") or ""),
            auth_session=auth_session,
        )
    except Exception as exc:
        log.warning("[auth] Supabase Callback fehlgeschlagen: %s", exc)
        return render_template("login.html", error="Anmeldung konnte nicht abgeschlossen werden.", oauth_url=None)


def _discord_identity_from_supabase_user(auth_user) -> dict | None:
    """Read provider identity data, never mutable user_metadata, for access checks."""
    if auth_user is None:
        return None
    identities = getattr(auth_user, "identities", None) or []
    for identity in identities:
        provider = getattr(identity, "provider", None)
        data = getattr(identity, "identity_data", None)
        if isinstance(identity, dict):
            provider = provider or identity.get("provider")
            data = data or identity.get("identity_data")
        if provider != "discord" or not isinstance(data, dict):
            continue
        discord_id = str(data.get("provider_id") or data.get("sub") or "")
        if not discord_id:
            continue
        username = data.get("global_name") or data.get("full_name") or data.get("user_name") or discord_id
        return {
            "id": discord_id,
            "username": str(username),
            "global_name": str(data.get("global_name") or username),
            "avatar_url": data.get("avatar_url"),
        }
    return None


def _complete_dashboard_login(discord_user: dict, *, auth_user_id: str | None = None,
                              auth_session=None):
    """Apply Discord authorization, then create the browser and RLS sessions."""

    uid  = discord_user["id"]
    av   = discord_user.get("avatar")
    disc = int(discord_user.get("discriminator") or 0) % 5

    server_roles = _build_server_roles(uid)

    if not _is_mbl({"id": uid}) and not _user_has_dashboard_access(uid, server_roles):
        return render_template("login.html",
            error="Kein Zugriff. Du bist auf keinem konfigurierten Server Staff-Mitglied "
                  "und hast keine eigenen Tickets oder Bewerbungen.",
            oauth_url=None)

    display_name = discord_user.get("global_name") or discord_user.get("username", "?")
    for sid in server_roles:
        m = _cached_member(sid, uid)
        if m and m.get("nick"):
            display_name = m["nick"]
            break

    dashboard_user = {
        "id":               uid,
        "username":         discord_user.get("global_name") or discord_user.get("username", "?"),
        "display_name":     display_name,
        "avatar":           (discord_user.get("avatar_url")
                             or (f"https://cdn.discordapp.com/avatars/{uid}/{av}.png?size=64"
                                 if av else f"https://cdn.discordapp.com/embed/avatars/{disc}.png")),
        "server_roles":     server_roles,
        "_roles_loaded_at": time.time(),
    }
    if auth_user_id:
        dashboard_user["auth_user_id"] = auth_user_id

    if DASHBOARD_AUTH_MODE == "supabase" and (not auth_user_id or auth_session is None):
        log.error("[auth] RLS-Anmeldung ohne Supabase-Identität abgelehnt.")
        return render_template("login.html", error="Anmeldung konnte nicht gesichert werden.", oauth_url=None)

    # Rotate the signed cookie after OAuth to prevent session fixation.  The
    # database record gives administrators a server-side revoke switch and a
    # durable count of the people who have used the dashboard.
    next_url = session.pop("next", None)
    session.clear()
    session.permanent = True
    session["user"] = dashboard_user
    identity_saved = _upsert_dashboard_user(dashboard_user, is_login=True)
    access_synced = _sync_dashboard_server_access(dashboard_user)
    if DASHBOARD_AUTH_MODE == "supabase" and (not identity_saved or not access_synced):
        session.clear()
        return render_template(
            "login.html",
            error="Die Dashboard-Berechtigungen konnten nicht gespeichert werden.",
            oauth_url=None,
        )
    persistent_session_id = _create_dashboard_session(dashboard_user, auth_session)
    if persistent_session_id:
        session["dashboard_session_id"] = persistent_session_id
        session["_dashboard_session_touched_at"] = time.time()
    elif DASHBOARD_AUTH_MODE == "supabase":
        session.clear()
        return render_template(
            "login.html",
            error="Die sichere Dashboard-Sitzung konnte nicht erstellt werden.",
            oauth_url=None,
        )
    else:
        session["dashboard_identity_store_unavailable"] = True

    # [FIX CRITICAL] Sicher aus session["next"] redirect – nur same-origin
    if next_url:
        parsed = url_parse(next_url)
        wb_parsed = url_parse(WEB_BASE_URL)
        if parsed.netloc and parsed.netloc != wb_parsed.netloc:
            log.warning(f"[auth] Open-Redirect-Versuch blockiert: {next_url}")
            next_url = None

    return redirect(next_url or url_for("dashboard"))

@app.route("/logout")
def logout():
    _revoke_dashboard_session(session.get("dashboard_session_id"))
    session.clear()
    return redirect(url_for("login"))

# ══════════════════════════════════════════════════════════════════════════════
# Seiten-Routen
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/dashboard")
@login_required
def dashboard():
    user = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    return render_template(
        "overview.html",
        user=user,
        server_id=server_id,
        moderation_access=has_moderation_access(user),
        is_mbl=_is_mbl(user),
    )

@app.route("/dashboard/tickets")
@login_required
def tickets():
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    return render_template("dashboard.html",
        user=user, active_tab="tickets", server_id=server_id,
        moderation_access=has_moderation_access(user),
        is_mbl=_is_mbl(user))

@app.route("/dashboard/applications")
@login_required
def applications():
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    return render_template("dashboard.html",
        user=user, active_tab="applications", server_id=server_id,
        moderation_access=has_moderation_access(user),
        is_mbl=_is_mbl(user))

@app.route("/dashboard/moderation")
@login_required
def moderation():
    user = session["user"]
    server_id = request.args.get("server_id") or next(
        (sid for sid in _load_all_server_ids() if can_see_moderation(user, sid)), ""
    )
    if server_id and not can_see_moderation(user, server_id):
        return render_template("error.html", code="403", title="Kein Zugriff", icon="🔒",
                               msg="Du hast keine Berechtigung für Moderationslogs."), 403
    return render_template("dashboard.html",
        user=user, active_tab="moderation", server_id=server_id,
        moderation_access=True, is_mbl=_is_mbl(user))

@app.route("/dashboard/tickets/<int:ticket_id>")
@login_required
def ticket_detail(ticket_id):
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    return render_template("ticket_view.html",
        user=user, ticket_id=ticket_id, server_id=server_id)

@app.route("/dashboard/applications/<int:app_id>")
@login_required
def application_detail(app_id):
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    return render_template("application_view.html",
        user=user, app_id=app_id, server_id=server_id)

@app.route("/dashboard/user")
@login_required
def user_profile_page():
    user = session["user"]
    return render_template(
        "user_profile.html",
        user=user,
        is_mbl=_is_mbl(user),
        moderation_access=has_moderation_access(user),
    )

def _first_accessible_server(user: dict) -> str:
    server_roles = user.get("server_roles") or {}
    if server_roles:
        return next(iter(server_roles))
    return ""

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/guild
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/dashboard/stats")
@login_required
def api_dashboard_stats():
    """Expose only aggregate dashboard adoption data to the owner account."""
    user = session["user"]
    if not _is_mbl(user):
        return jsonify({"error": "Kein Zugriff"}), 403
    population = _dashboard_population()
    if population is None:
        return jsonify({"error": "Dashboard-Statistik ist noch nicht verfügbar"}), 503
    return jsonify(population)


@app.route("/api/dashboard/overview")
@login_required
def api_dashboard_overview():
    """Return the already-authorized operational data used by the home view.

    This deliberately builds on the same row-level checks as the detailed
    ticket and application endpoints.  The overview is a convenience view,
    never a broader authorization surface.
    """
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)

    if not server_id:
        return jsonify({
            "server": None,
            "counts": {"open_tickets": 0, "open_applications": 0},
            "events": [],
            "activity": [],
        })

    server_roles = user.get("server_roles") or {}
    if not _is_mbl(user) and server_id not in server_roles:
        return jsonify({"error": "Kein Zugriff auf diesen Server"}), 403

    guild = _cached_guild(server_id)
    server = {
        "id": server_id,
        "name": (guild or {}).get("name") or server_id,
        "icon": _guild_icon_url(guild),
    }

    try:
        ticket_rows = (
            sb("tickets")
            .select("ticket_id,title,module,status,creator_id,added_users,created_at")
            .eq("server_id", server_id)
            .order("created_at", desc=True)
            .limit(100)
            .execute()
            .data
            or []
        )
        application_rows = (
            sb("applications")
            .select("app_id,creator_id,creator_name,minecraft_name,status,created_at")
            .eq("server_id", server_id)
            .order("created_at", desc=True)
            .limit(100)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        log.error("[api_dashboard_overview] DB-Fehler: %s", exc)
        return jsonify({"error": "Übersichtsdaten konnten nicht geladen werden."}), 503

    visible_tickets = [
        row for row in ticket_rows if can_see_ticket(user, row, server_id)
    ]
    visible_applications = [
        row for row in application_rows if can_see_application(user, row, server_id)
    ]

    def _is_open(value: object) -> bool:
        return str(value or "").lower() in {"open", "pending"}

    activity = [
        {
            "type": "ticket",
            "id": row.get("ticket_id"),
            "title": row.get("title") or f"Ticket #{row.get('ticket_id')}",
            "status": row.get("status") or "open",
            "status_label": "Offen" if _is_open(row.get("status")) else "Geschlossen",
            "created_at": (row.get("created_at") or "")[:10],
        }
        for row in visible_tickets
        if _is_open(row.get("status"))
    ] + [
        {
            "type": "application",
            "id": row.get("app_id"),
            "title": row.get("creator_name") or f"Bewerbung #{row.get('app_id')}",
            "status": row.get("status") or "pending",
            "status_label": "Ausstehend" if _is_open(row.get("status")) else str(row.get("status") or "Unbekannt"),
            "created_at": (row.get("created_at") or "")[:10],
        }
        for row in visible_applications
        if _is_open(row.get("status"))
    ]
    activity.sort(key=lambda row: row.get("created_at") or "", reverse=True)

    # Event data is supplementary.  Older deployments may not have migrated
    # it yet, so it must not block staff from their ticket/application view.
    events = []
    try:
        event_rows = (
            sb("events")
            .select("id,title,description,start_time,status,archived")
            .eq("guild_id", server_id)
            .eq("archived", False)
            .limit(25)
            .execute()
            .data
            or []
        )
        status_labels = {
            "upcoming": "Geplant",
            "live": "Live",
            "postponed": "Verschoben",
            "finished": "Beendet",
        }
        events = [
            {
                "id": row.get("id"),
                "title": row.get("title") or "Unbenanntes Event",
                "description": row.get("description") or "",
                "start_time": row.get("start_time") or "",
                "status_label": status_labels.get(str(row.get("status") or "").lower(), row.get("status") or "Geplant"),
            }
            for row in event_rows
            if str(row.get("status") or "upcoming").lower() in {"upcoming", "live", "postponed"}
        ]
        events.sort(key=lambda row: row["start_time"] or "~")
    except Exception as exc:
        log.info("[api_dashboard_overview] Eventdaten nicht verfügbar: %s", exc)

    return jsonify({
        "server": server,
        "counts": {
            "open_tickets": sum(_is_open(row.get("status")) for row in visible_tickets),
            "open_applications": sum(_is_open(row.get("status")) for row in visible_applications),
        },
        "events": events[:1],
        "activity": activity[:6],
    })

@app.route("/api/guild")
@login_required
def api_guild():
    user         = session["user"]
    server_roles = user.get("server_roles") or {}
    user_servers = set(server_roles.keys())

    if _is_mbl(user):
        user_servers = set(_load_all_server_ids())

    def _enrich(rows, access_check=None):
        out = []
        for row in rows:
            sid = row.get("server_id", "")
            if not _is_mbl(user) and sid not in user_servers:
                continue
            if access_check and not access_check(user, sid):
                continue
            g = _cached_guild(sid)
            out.append({
                "server_id":  sid,
                "guild_name": g.get("name", sid) if g else sid,
                "guild_icon": _guild_icon_url(g),
            })
        return out

    try:
        ticket_rows = sb("ticket_servers").select("server_id").execute().data or []
        app_rows    = sb("application_servers").select("server_id").execute().data or []
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    all_servers = _enrich([{"server_id": sid} for sid in _load_all_server_ids()])
    return jsonify({
        # `servers` is the unified source for navigation and setup.  The two
        # feature-specific lists stay for backwards-compatible ticket/app views.
        "servers": all_servers,
        "ticket_servers": _enrich(ticket_rows),
        "app_servers":    _enrich(app_rows),
        "moderation_servers": _enrich(
            [{"server_id": sid} for sid in _load_all_server_ids()],
            can_see_moderation,
        ),
    })


@app.route("/api/setup/refresh-roles", methods=["POST"])
@login_required
def api_refresh_own_setup_roles():
    """Refresh only the signed-in user's Discord memberships."""
    user = session["user"]
    uid = str(user.get("id") or "")
    if not uid.isdigit():
        return jsonify({"error": "Ungültige Sitzung."}), 401
    with _cache_lock:
        for sid in (user.get("server_roles") or {}):
            _member_cache.pop(f"{sid}:{uid}", None)
            _discord_response_cache.pop(f"/guilds/{sid}/members/{uid}", None)
    roles = _build_server_roles(uid)
    session["user"] = {**user, "server_roles": roles, "_roles_loaded_at": time.time()}
    _sync_dashboard_server_access(session["user"])
    return jsonify({"ok": True})

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/tickets
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/tickets")
@login_required
def api_tickets():
    sb = lambda table: dashboard_sb(table, server_id)
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    status_f  = request.args.get("status", "")
    module_f  = request.args.get("module", "")
    sort_f    = request.args.get("sort", "newest")
    legacy_f  = request.args.get("legacy", "")

    if not server_id:
        return jsonify({"tickets": [], "modules": []})

    if not _is_mbl(user) and server_id not in (user.get("server_roles") or {}):
        return jsonify({"tickets": [], "modules": [], "error": "Kein Zugriff auf diesen Server"})

    q = sb("tickets").select(
        "ticket_id,title,module,status,creator_id,creator_name,added_users,created_at,imported,import_source"
    ).eq("server_id", server_id)

    if status_f:
        q = q.eq("status", status_f)
    if module_f:
        q = q.eq("module", module_f)

    if legacy_f in ("0", "1"):
        try:
            q = q.eq("imported", legacy_f == "1")
        except Exception as e:
            log.warning(f"[api_tickets] Legacy-Filter fehlgeschlagen: {e}")

    if sort_f == "oldest":
        q = q.order("created_at", desc=False)
    elif sort_f == "name_asc":
        q = q.order("creator_name", desc=False)
    elif sort_f == "name_desc":
        q = q.order("creator_name", desc=True)
    else:
        q = q.order("created_at", desc=True)

    try:
        rows = q.execute().data or []
    except Exception as e:
        log.error(f"[api_tickets] DB-Fehler: {e}")
        if legacy_f in ("0", "1"):
            try:
                q2 = sb("tickets").select(
                    "ticket_id,title,module,status,creator_id,creator_name,added_users,created_at,imported,import_source"
                ).eq("server_id", server_id)
                if status_f:
                    q2 = q2.eq("status", status_f)
                if module_f:
                    q2 = q2.eq("module", module_f)
                if sort_f == "oldest":
                    q2 = q2.order("created_at", desc=False)
                elif sort_f == "name_asc":
                    q2 = q2.order("creator_name", desc=False)
                elif sort_f == "name_desc":
                    q2 = q2.order("creator_name", desc=True)
                else:
                    q2 = q2.order("created_at", desc=True)
                rows = q2.execute().data or []
            except Exception as e2:
                return jsonify({"error": str(e2)}), 500
        else:
            return jsonify({"error": str(e)}), 500

    out     = []
    modules = set()
    for t in rows:
        if not can_see_ticket(user, t, server_id):
            continue
        if t.get("module"):
            modules.add(t["module"])
        tid = t.get("ticket_id")
        out.append({
            "ticket_id":     tid,
            "title":         t.get("title") or f"Ticket #{tid}",
            "module":        t.get("module", ""),
            "status":        t.get("status", "open"),
            "creator_id":    t.get("creator_id", ""),
            "creator_name":  t.get("creator_name") or "Unbekannt",
            "created_at":    (t.get("created_at") or "")[:10],
            "imported":      bool(t.get("imported", False)),
            "import_source": t.get("import_source") or "",
        })

    return jsonify({"tickets": out, "modules": sorted(modules)})

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/tickets/search
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/tickets/search")
@login_required
def api_tickets_search():
    sb = lambda table: dashboard_sb(table, server_id)
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    q_str     = request.args.get("q", "").strip()

    if not server_id:
        return jsonify({"tickets": [], "error": "Kein Server ausgewählt"})
    if len(q_str) < 2:
        return jsonify({"tickets": []})
    if not _is_mbl(user) and server_id not in (user.get("server_roles") or {}):
        return jsonify({"tickets": [], "error": "Kein Zugriff auf diesen Server"})

    search_pattern = f"%{q_str}%"
    found_ticket_ids: set[int] = set()
    ticket_map: dict[int, dict] = {}

    try:
        for field in ["creator_name", "title", "description"]:
            r = sb("tickets").select(
                "ticket_id,title,module,status,creator_id,creator_name,added_users,created_at,imported,import_source"
            ).eq("server_id", server_id).ilike(field, search_pattern).execute()
            for t in (r.data or []):
                tid = t["ticket_id"]
                found_ticket_ids.add(tid)
                ticket_map[tid] = t
    except Exception as e:
        log.error(f"[tickets_search] Metadaten-Suche: {e}")
        return jsonify({"error": str(e)}), 500

    try:
        r4 = sb("ticket_messages").select("ticket_id")\
            .eq("server_id", server_id).ilike("content", search_pattern).execute()
        msg_ticket_ids = list({row["ticket_id"] for row in (r4.data or [])
                               if row["ticket_id"] not in found_ticket_ids})
        for tid in msg_ticket_ids[:50]:
            if tid in ticket_map:
                continue
            try:
                tr = sb("tickets").select(
                    "ticket_id,title,module,status,creator_id,creator_name,added_users,created_at,imported,import_source"
                ).eq("server_id", server_id).eq("ticket_id", tid).execute()
                if tr.data:
                    ticket_map[tid] = tr.data[0]
                    found_ticket_ids.add(tid)
            except Exception:
                pass
    except Exception as e:
        log.warning(f"[tickets_search] Nachrichten-Suche: {e}")

    out = []
    for tid in sorted(found_ticket_ids, reverse=True):
        t = ticket_map.get(tid)
        if not t or not can_see_ticket(user, t, server_id):
            continue
        out.append({
            "ticket_id":     tid,
            "title":         t.get("title") or f"Ticket #{tid}",
            "module":        t.get("module", ""),
            "status":        t.get("status", "open"),
            "creator_id":    t.get("creator_id", ""),
            "creator_name":  t.get("creator_name") or "Unbekannt",
            "created_at":    (t.get("created_at") or "")[:10],
            "imported":      bool(t.get("imported", False)),
            "import_source": t.get("import_source") or "",
        })

    return jsonify({"tickets": out, "query": q_str, "total": len(out)})

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/tickets/<id>
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/tickets/<int:ticket_id>")
@login_required
def api_ticket_detail(ticket_id):
    from bot.features.tickets.storage import load_ticket, load_messages, load_participants
    user = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)

    if not server_id:
        return jsonify({"error": "server_id fehlt"}), 400

    client = _dashboard_client(user, server_id)
    ticket = load_ticket(server_id, ticket_id, client=client)
    if not ticket:
        return jsonify({"error": "Ticket nicht gefunden"}), 404

    if not can_see_ticket(user, ticket, server_id):
        return jsonify({"error": "Kein Zugriff auf dieses Ticket"}), 403

    messages = []
    for m in load_messages(server_id, ticket_id, client=client):
        messages.append({
            "id": m.get("id"),
            "discord_message_id": m.get("discord_message_id"),
            "timestamp": (m.get("timestamp") or "")[:16].replace("T", " "),
            "content": m.get("content") or m.get("message", ""),
            "attachments": m.get("attachments") or [],
            "user_name": m.get("user", "?"),
            "user_id": m.get("user_id", ""),
            "is_deleted": bool(m.get("is_deleted", False)),
            "deleted_at": (m.get("deleted_at") or "")[:16].replace("T", " ")
            if m.get("deleted_at") else None,
            "edit_history": [
                {
                    "content": e.get("content", ""),
                    "edited_at": (e.get("edited_at") or "")[:16].replace("T", " "),
                }
                for e in (m.get("edit_history") or [])
            ],
        })

    try:
        participants_raw = load_participants(server_id, ticket_id, client=client)
        participants = [
            {
                "user_id": p.get("user_id", ""),
                "user_name": p.get("user_name", "?"),
                "avatar_url": p.get("avatar_url"),
                "action": p.get("action", "message"),
                "message_count": p.get("message_count", 0),
                "first_seen": (p.get("first_seen") or "")[:16].replace("T", " "),
                "last_seen": (p.get("last_seen") or "")[:16].replace("T", " "),
            }
            for p in participants_raw
        ]
    except Exception as e:
        log.warning(f"[api_ticket_detail] Participants-Load fehlgeschlagen: {e}")
        participants = []

    tid = ticket.get("ticket_id") or ticket.get("id")
    return jsonify({
        "ticket": {
            "ticket_id": tid,
            "title": ticket.get("title") or f"Ticket #{tid}",
            "module": ticket.get("module", ""),
            "status": ticket.get("status", "open"),
            "description": ticket.get("description", ""),
            "creator_id": ticket.get("creator_id", ""),
            "creator_name": ticket.get("creator_name") or "Unbekannt",
            "claimed_by": ticket.get("claimed_by"),
            "added_users": ticket.get("added_users") or [],
            "created_at": (ticket.get("created_at") or "")[:16].replace("T", " "),
            "closed_at": (ticket.get("closed_at") or "")[:16].replace("T", " "),
            "imported": bool(ticket.get("imported", False)),
            "import_source": ticket.get("import_source") or "",
            "can_manage": can_manage_ticket(user, ticket, server_id),
        },
        "messages": messages,
        "participants": participants,
        "server_id": server_id,
    })


def _run_bot_action(bot, coroutine, timeout: int = 90):
    import asyncio
    import contextvars
    try:
        loop = bot.loop
    except Exception:
        loop = None
    if not loop or loop.is_closed() or not loop.is_running():
        coroutine.close()
        raise RuntimeError("Der Bot ist derzeit nicht bereit.")
    # Bot manager routines must use the backend service client. Do not copy the
    # Flask request's user JWT into the Discord event loop context.
    future = contextvars.Context().run(asyncio.run_coroutine_threadsafe, coroutine, loop)
    try:
        return future.result(timeout=timeout)
    except TimeoutError:
        future.cancel()
        raise RuntimeError("Die Aktion hat zu lange gedauert. Bitte Status erneut laden.")


@app.route("/api/tickets/<int:ticket_id>/actions", methods=["POST"])
@login_required
def api_ticket_action(ticket_id: int):
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or ""
    if not server_id:
        return jsonify({"error": "server_id fehlt."}), 400
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    if action != "close":
        return jsonify({"error": "Diese Ticket-Aktion wird nicht unterstützt."}), 400

    try:
        rows = (sb("tickets").select("*").eq("server_id", server_id)
                .eq("ticket_id", ticket_id).limit(1).execute().data or [])
    except Exception as exc:
        log.error("[api_ticket_action] Ticket konnte nicht geladen werden: %s", exc)
        return jsonify({"error": "Ticket konnte nicht geladen werden."}), 503
    if not rows:
        return jsonify({"error": "Ticket nicht gefunden."}), 404
    ticket = rows[0]
    if not can_manage_ticket(user, ticket, server_id):
        return jsonify({"error": "Du darfst dieses Ticket nicht schließen."}), 403
    if str(ticket.get("status") or "open").lower() != "open":
        return jsonify({"error": "Dieses Ticket ist bereits geschlossen."}), 409

    bot = get_bot_instance()
    if not bot or not bot.is_ready():
        return jsonify({"error": "Der Bot ist derzeit offline. Schließen ist nicht verfügbar."}), 503

    async def close_ticket_from_dashboard():
        from bot.features.applications.actions import ApiActor
        from bot.features.tickets.manager import TicketManager
        from bot.features.tickets.storage import load_ticket, update_ticket
        guild = bot.get_guild(int(server_id))
        current = load_ticket(server_id, ticket_id)
        if not current:
            raise RuntimeError("Ticket nicht gefunden.")
        if str(current.get("status") or "open").lower() != "open":
            raise RuntimeError("Dieses Ticket ist bereits geschlossen.")
        actor = ApiActor(str(user.get("display_name") or user.get("username") or "Dashboard"))
        channel_id = current.get("channel_id")
        channel = guild.get_channel(int(channel_id)) if guild and channel_id and str(channel_id).isdigit() else None
        if guild and channel:
            await TicketManager.close_ticket(guild, channel, current, actor)
        else:
            now = _utc_now().isoformat()
            update_ticket(server_id, ticket_id, {
                "status": "closed", "closed_at": now, "closed_by": str(actor.id),
            })
        return True

    try:
        _run_bot_action(bot, close_ticket_from_dashboard())
        return jsonify({"ok": True, "status": "closed"})
    except Exception as exc:
        log.error("[api_ticket_action] Schließen fehlgeschlagen: %s", exc)
        return jsonify({"error": str(exc) or "Ticket konnte nicht geschlossen werden."}), 409

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/moderation
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/moderation")
@login_required
def api_moderation():
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or ""
    action_f = request.args.get("action", "").strip()
    query_text = request.args.get("q", "").strip().lower()

    if not server_id:
        return jsonify({"logs": []})
    if not can_see_moderation(user, server_id):
        return jsonify({"error": "Keine Berechtigung für Moderationslogs."}), 403

    try:
        query = (sb("moderation_logs")
                 .select("id,server_id,action,audit_action,target_id,target_name,moderator_id,moderator_name,reason,source,created_at")
                 .eq("server_id", server_id)
                 .order("created_at", desc=True)
                 .limit(500))
        rows = query.execute().data or []
    except Exception as e:
        log.error(f"[api_moderation] DB-Fehler: {e}")
        return jsonify({"error": "Moderationslogs konnten nicht geladen werden."}), 500

    actions = sorted({str(row.get("action") or "") for row in rows if row.get("action")})
    if action_f:
        rows = [row for row in rows if str(row.get("action") or "") == action_f]
    if query_text:
        def contains(row: dict) -> bool:
            return query_text in " ".join(str(row.get(k) or "") for k in (
                "action", "audit_action", "target_id", "target_name", "moderator_id",
                "moderator_name", "reason", "source",
            )).lower()
        rows = [row for row in rows if contains(row)]

    return jsonify({"logs": rows, "actions": actions})


@app.route("/api/moderation/<int:log_id>")
@login_required
def api_moderation_detail(log_id: int):
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or ""
    if not server_id or not can_see_moderation(user, server_id):
        return jsonify({"error": "Keine Berechtigung für Moderationslogs."}), 403
    try:
        rows = (sb("moderation_logs").select("*").eq("server_id", server_id)
                .eq("id", log_id).limit(1).execute().data or [])
    except Exception as e:
        log.error(f"[api_moderation_detail] DB-Fehler: {e}")
        return jsonify({"error": "Details konnten nicht geladen werden."}), 500
    if not rows:
        return jsonify({"error": "Moderationslog nicht gefunden."}), 404
    return jsonify({"log": rows[0]})


@app.route("/api/moderation/person/<target_id>", methods=["GET", "POST"])
@login_required
def api_moderation_person(target_id: str):
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or ""
    if not server_id or not can_see_moderation(user, server_id):
        return jsonify({"error": "Keine Berechtigung für Moderationslogs."}), 403
    if not target_id.isdigit():
        return jsonify({"error": "Ungültige Nutzer-ID."}), 400

    if request.method == "POST":
        if not _can_add_moderation_note(user, server_id):
            return jsonify({"error": "Keine Berechtigung für Moderationsnotizen."}), 403
        payload = request.get_json(silent=True) or {}
        reason = str(payload.get("reason") or "").strip()
        target_name = str(payload.get("target_name") or "").strip()[:100]
        if not reason:
            return jsonify({"error": "Bitte gib eine Notiz ein."}), 400
        if len(reason) > 2000:
            return jsonify({"error": "Notizen dürfen höchstens 2000 Zeichen lang sein."}), 400
        moderator_name = user.get("display_name") or user.get("global_name") or user.get("username") or str(user.get("id", "Dashboard"))
        try:
            result = sb("moderation_logs").insert({
                "server_id": server_id,
                "action": "note",
                "target_id": target_id,
                "target_name": target_name or target_id,
                "moderator_id": str(user.get("id") or ""),
                "moderator_name": str(moderator_name)[:100],
                "reason": reason,
                "source": "dashboard",
                "created_at": _utc_now().isoformat(),
            }).execute()
            row = (result.data or [None])[0]
            return jsonify({"log": row}), 201
        except Exception as exc:
            log.error("[api_moderation_person] Notiz konnte nicht gespeichert werden: %s", exc)
            return jsonify({"error": "Notiz konnte nicht gespeichert werden."}), 503

    try:
        rows = (sb("moderation_logs").select(
            "id,server_id,action,audit_action,target_id,target_name,moderator_id,moderator_name,reason,source,created_at,duration_seconds,until,audit_details"
        ).eq("server_id", server_id).eq("target_id", target_id)
         .order("created_at", desc=True).limit(200).execute().data or [])
    except Exception as exc:
        log.error("[api_moderation_person] Verlauf konnte nicht geladen werden: %s", exc)
        return jsonify({"error": "Moderationsverlauf konnte nicht geladen werden."}), 503
    return jsonify({"logs": rows, "can_add_note": _can_add_moderation_note(user, server_id)})


@app.route("/api/dashboard/health")
@login_required
def api_dashboard_health():
    user = session["user"]
    if not _is_mbl(user):
        return jsonify({"error": "Kein Zugriff"}), 403

    bot = get_bot_instance()
    bot_ready = bool(bot and bot.is_ready())
    critical_cogs = {
        "Moderation": "ModerationCog",
        "Tickets": "TicketsCog",
        "Bewerbungen": "ApplicationsCog",
        "Backups": "BackupCog",
    }
    loaded_cogs = getattr(bot, "cogs", {}) if bot else {}
    features = [{"name": label, "ok": cog_name in loaded_cogs} for label, cog_name in critical_cogs.items()]

    database_ok = False
    database_error = None
    try:
        sb("moderation_logs").select("id").limit(1).execute()
        database_ok = True
    except Exception as exc:
        database_error = str(exc)[:240]

    latest_error = None
    log_path = os.path.join(os.getcwd(), "Log", "app.log")
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as log_file:
            for line in reversed(log_file.readlines()[-2000:]):
                if " ERROR:" in line or " CRITICAL:" in line:
                    latest_error = line.strip()[-500:]
                    break
    except OSError:
        pass

    backups = []
    backup_error = None
    try:
        backups = (service_sb("database_backups").select("filename,created_at,total_rows")
                   .order("created_at", desc=True).limit(100).execute().data or [])
    except Exception as exc:
        backup_error = str(exc)[:240]
    latest_backup = ({"name": backups[0].get("filename"), "created_at": backups[0].get("created_at"), "total_rows": backups[0].get("total_rows", 0)} if backups else None)
    backup_cog = loaded_cogs.get("BackupCog")
    backup_last_error = getattr(backup_cog, "_last_error", None) if backup_cog else None
    backup_interval_hours = 24.0
    try:
        from bot.core.database_backup import get_backup_interval_hours
        backup_interval_hours = get_backup_interval_hours()
    except Exception:
        pass
    backup_fresh = False
    if latest_backup and latest_backup.get("created_at"):
        try:
            backup_at = datetime.fromisoformat(str(latest_backup["created_at"]).replace("Z", "+00:00"))
            if backup_at.tzinfo is None:
                backup_at = backup_at.replace(tzinfo=timezone.utc)
            backup_fresh = (_utc_now() - backup_at).total_seconds() <= backup_interval_hours * 5400
        except (TypeError, ValueError):
            pass

    return jsonify({
        "bot": {"ok": bot_ready, "label": "Online" if bot_ready else "Offline"},
        "database": {"ok": database_ok, "label": "Erreichbar" if database_ok else "Fehler", "error": database_error},
        "features": features,
        "latest_error": latest_error or database_error or backup_last_error,
        "backup": {
            "ok": backup_fresh and not backup_error and not backup_last_error,
            "label": "Aktuell" if backup_fresh and not backup_error and not backup_last_error else "Prüfen",
            "latest": latest_backup,
            "count": len(backups),
            "error": backup_error or backup_last_error or ("Letztes Backup liegt außerhalb des erwarteten Intervalls." if latest_backup and not backup_fresh else None),
        },
        "checked_at": _utc_now().isoformat(),
    })

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/applications
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/applications")
@login_required
def api_applications():
    sb = lambda table: dashboard_sb(table, server_id)
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    status_f  = request.args.get("status", "")
    sort_f    = request.args.get("sort", "newest")
    legacy_f  = request.args.get("legacy", "")

    if not server_id:
        return jsonify({"applications": []})
    if not _is_mbl(user) and server_id not in (user.get("server_roles") or {}):
        return jsonify({"applications": [], "error": "Kein Zugriff auf diesen Server"})

    q = sb("applications").select(
        "app_id,creator_id,creator_name,minecraft_name,status,created_at,imported,import_source"
    ).eq("server_id", server_id)

    if status_f:
        q = q.eq("status", status_f)
    if legacy_f in ("0", "1"):
        try:
            q = q.eq("imported", legacy_f == "1")
        except Exception as e:
            log.warning(f"[api_applications] Legacy-Filter fehlgeschlagen: {e}")

    if sort_f == "oldest":
        q = q.order("created_at", desc=False)
    elif sort_f == "name_asc":
        q = q.order("creator_name", desc=False)
    elif sort_f == "name_desc":
        q = q.order("creator_name", desc=True)
    else:
        q = q.order("created_at", desc=True)

    try:
        rows = q.execute().data or []
    except Exception as e:
        log.error(f"[api_applications] DB-Fehler: {e}")
        if legacy_f in ("0", "1"):
            try:
                q2 = sb("applications").select(
                    "app_id,creator_id,creator_name,minecraft_name,status,created_at,imported,import_source"
                ).eq("server_id", server_id)
                if status_f:
                    q2 = q2.eq("status", status_f)
                if sort_f == "oldest":
                    q2 = q2.order("created_at", desc=False)
                elif sort_f == "name_asc":
                    q2 = q2.order("creator_name", desc=False)
                elif sort_f == "name_desc":
                    q2 = q2.order("creator_name", desc=True)
                else:
                    q2 = q2.order("created_at", desc=True)
                rows = q2.execute().data or []
            except Exception as e2:
                return jsonify({"error": str(e2)}), 500
        else:
            return jsonify({"error": str(e)}), 500

    out = []
    for a in rows:
        if not can_see_application(user, a, server_id):
            continue
        aid = a.get("app_id") or a.get("id")
        out.append({
            "app_id":         aid,
            "creator_id":     a.get("creator_id", ""),
            "creator_name":   a.get("creator_name") or "Unbekannt",
            "minecraft_name": a.get("minecraft_name", ""),
            "status":         a.get("status", "open"),
            "created_at":     (a.get("created_at") or "")[:10],
            "imported":       bool(a.get("imported", False)),
            "import_source":  a.get("import_source") or "",
        })
    return jsonify({"applications": out})

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/applications/search
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/applications/search")
@login_required
def api_applications_search():
    sb = lambda table: dashboard_sb(table, server_id)
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    q_str     = request.args.get("q", "").strip()

    if not server_id:
        return jsonify({"applications": [], "error": "Kein Server ausgewählt"})
    if len(q_str) < 2:
        return jsonify({"applications": []})
    if not _is_mbl(user) and server_id not in (user.get("server_roles") or {}):
        return jsonify({"applications": [], "error": "Kein Zugriff auf diesen Server"})

    search_pattern = f"%{q_str}%"
    found_app_ids: set[int] = set()
    app_map: dict[int, dict] = {}

    for field in ["creator_name", "minecraft_name", "content"]:
        try:
            r = sb("applications").select(
                "app_id,creator_id,creator_name,minecraft_name,status,created_at,imported,import_source"
            ).eq("server_id", server_id).ilike(field, search_pattern).execute()
            for a in (r.data or []):
                aid = a["app_id"]
                found_app_ids.add(aid)
                app_map[aid] = a
        except Exception as e:
            log.warning(f"[applications_search] Suche in {field}: {e}")

    try:
        r_msg = sb("application_messages").select("app_id")\
            .eq("server_id", server_id).ilike("content", search_pattern).execute()
        msg_app_ids = list({row["app_id"] for row in (r_msg.data or [])
                            if row["app_id"] not in found_app_ids})
        for aid in msg_app_ids[:50]:
            if aid in app_map:
                continue
            try:
                ar = sb("applications").select(
                    "app_id,creator_id,creator_name,minecraft_name,status,created_at,imported,import_source"
                ).eq("server_id", server_id).eq("app_id", aid).execute()
                if ar.data:
                    app_map[aid] = ar.data[0]
                    found_app_ids.add(aid)
            except Exception:
                pass
    except Exception as e:
        log.warning(f"[applications_search] Nachrichten-Suche: {e}")

    out = []
    for aid in sorted(found_app_ids, reverse=True):
        a = app_map.get(aid)
        if not a or not can_see_application(user, a, server_id):
            continue
        out.append({
            "app_id":         aid,
            "creator_id":     a.get("creator_id", ""),
            "creator_name":   a.get("creator_name") or "Unbekannt",
            "minecraft_name": a.get("minecraft_name", ""),
            "status":         a.get("status", "open"),
            "created_at":     (a.get("created_at") or "")[:10],
            "imported":       bool(a.get("imported", False)),
            "import_source":  a.get("import_source") or "",
        })

    return jsonify({"applications": out, "query": q_str, "total": len(out)})

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/applications/<id>
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/applications/<int:app_id>")
@login_required
def api_application_detail(app_id):
    from bot.features.applications.manager import (
        load_application, load_app_messages, load_app_participants
    )
    user = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)

    if not server_id:
        return jsonify({"error": "server_id fehlt"}), 400

    client = _dashboard_client(user, server_id)
    app_data = load_application(server_id, app_id, client=client)
    if not app_data:
        return jsonify({"error": "Bewerbung nicht gefunden"}), 404

    if not can_see_application(user, app_data, server_id):
        return jsonify({"error": "Kein Zugriff auf diese Bewerbung"}), 403

    messages = []
    for m in load_app_messages(server_id, app_id, client=client):
        messages.append({
            "id": m.get("id"),
            "discord_message_id": m.get("discord_message_id"),
            "timestamp": (m.get("timestamp") or "")[:16].replace("T", " "),
            "content": m.get("content") or m.get("message", ""),
            "attachments": m.get("attachments") or [],
            "user_name": m.get("user", "?"),
            "user_id": m.get("user_id", ""),
            "is_deleted": bool(m.get("is_deleted", False)),
            "deleted_at": (m.get("deleted_at") or "")[:16].replace("T", " ")
            if m.get("deleted_at") else None,
            "edit_history": [
                {
                    "content": e.get("content", ""),
                    "edited_at": (e.get("edited_at") or "")[:16].replace("T", " "),
                }
                for e in (m.get("edit_history") or [])
            ],
        })

    try:
        participants_raw = load_app_participants(server_id, app_id, client=client)
        participants = [
            {
                "user_id": p.get("user_id", ""),
                "user_name": p.get("user_name", "?"),
                "avatar_url": p.get("avatar_url"),
                "action": p.get("action", "message"),
                "message_count": p.get("message_count", 0),
                "first_seen": (p.get("first_seen") or "")[:16].replace("T", " "),
                "last_seen": (p.get("last_seen") or "")[:16].replace("T", " "),
            }
            for p in participants_raw
        ]
    except Exception as e:
        log.warning(f"[api_application_detail] Participants-Load fehlgeschlagen: {e}")
        participants = []

    aid = app_data.get("app_id") or app_data.get("id")
    return jsonify({
        "app": {
            "app_id": aid,
            "creator_id": app_data.get("creator_id", ""),
            "creator_name": app_data.get("creator_name") or "Unbekannt",
            "minecraft_name": app_data.get("minecraft_name", ""),
            "status": app_data.get("status", "open"),
            "rejection_reason": app_data.get("rejection_reason", ""),
            "answers": app_data.get("answers") or [],
            "content": app_data.get("content", ""),
            "created_at": (app_data.get("created_at") or "")[:10],
            "closed_at": (app_data.get("closed_at") or "")[:10],
            "claimed_by": app_data.get("claimed_by"),
            "imported": bool(app_data.get("imported", False)),
            "import_source": app_data.get("import_source") or "",
            "can_manage": can_manage_application(user, server_id),
            "has_channel": bool(app_data.get("channel_id") and not app_data.get("channel_closed_at")),
            "channel_closed_at": app_data.get("channel_closed_at"),
        },
        "messages": messages,
        "participants": participants,
        "server_id": server_id,
    })


@app.route("/api/applications/<int:app_id>/actions", methods=["POST"])
@login_required
def api_application_action(app_id: int):
    sb = lambda table: dashboard_sb(table, server_id)
    user = session["user"]
    server_id = request.args.get("server_id") or ""
    if not server_id:
        return jsonify({"error": "server_id fehlt."}), 400
    payload = request.get_json(silent=True) or {}
    action = str(payload.get("action") or "").strip().lower()
    reason = str(payload.get("reason") or "").strip()
    action_map = {"accept": "annehmen", "reject": "ablehnen", "close": "schliessen"}
    if action not in action_map:
        return jsonify({"error": "Diese Bewerbungsaktion wird nicht unterstützt."}), 400
    if action == "reject" and not reason:
        return jsonify({"error": "Bitte gib einen Ablehnungsgrund ein."}), 400
    if len(reason) > 1000:
        return jsonify({"error": "Der Ablehnungsgrund darf höchstens 1000 Zeichen lang sein."}), 400

    try:
        rows = (sb("applications").select("*").eq("server_id", server_id)
                .eq("app_id", app_id).limit(1).execute().data or [])
    except Exception as exc:
        log.error("[api_application_action] Bewerbung konnte nicht geladen werden: %s", exc)
        return jsonify({"error": "Bewerbung konnte nicht geladen werden."}), 503
    if not rows:
        return jsonify({"error": "Bewerbung nicht gefunden."}), 404
    application = rows[0]
    if not can_manage_application(user, server_id):
        return jsonify({"error": "Du darfst diese Bewerbung nicht bearbeiten."}), 403
    if action in {"accept", "reject"} and application.get("status") != "open":
        return jsonify({"error": "Nur offene Bewerbungen können angenommen oder abgelehnt werden."}), 409
    if action == "close" and (application.get("status") == "closed" or application.get("channel_closed_at")):
        return jsonify({"error": "Diese Bewerbung ist bereits geschlossen."}), 409

    bot = get_bot_instance()
    if not bot or not bot.is_ready():
        return jsonify({"error": "Der Bot ist derzeit offline. Die Aktion ist nicht verfügbar."}), 503

    async def perform_dashboard_action():
        from bot.features.applications.actions import ApiActor, perform_action
        from bot.features.applications.manager import ApplicationManager, load_application
        current = load_application(server_id, app_id)
        if not current:
            raise RuntimeError("Bewerbung nicht gefunden.")
        guild = bot.get_guild(int(server_id))
        if not guild:
            raise RuntimeError("Der Bot ist nicht mehr auf diesem Server.")
        channel_id = current.get("channel_id")
        channel = guild.get_channel(int(channel_id)) if channel_id and str(channel_id).isdigit() else None
        if not channel and action == "close" and current.get("imported"):
            from bot.features.applications.manager import update_application
            update_application(server_id, app_id, {
                "status": "closed", "closed_at": _utc_now().isoformat(),
                "closed_by": str(user.get("id") or "Dashboard"),
            })
            return load_application(server_id, app_id)
        if not channel:
            raise RuntimeError("Der zugehörige Discord-Kanal wurde nicht gefunden.")
        cfg = await ApplicationManager.get_server_config(server_id)
        if not cfg:
            raise RuntimeError("Die Bewerbungs-Konfiguration für diesen Server fehlt.")
        actor = ApiActor(str(user.get("display_name") or user.get("username") or "Dashboard"))
        await perform_action(
            action=action_map[action], app=current, guild=guild, channel=channel,
            actor=actor, cfg=cfg, bot=bot, reason=reason or None, staff_override=True,
        )
        return load_application(server_id, app_id)

    try:
        updated = _run_bot_action(bot, perform_dashboard_action())
        return jsonify({"ok": True, "status": (updated or {}).get("status")})
    except Exception as exc:
        log.error("[api_application_action] Aktion fehlgeschlagen: %s", exc)
        return jsonify({"error": str(exc) or "Bewerbungsaktion konnte nicht ausgeführt werden."}), 409

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/member
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/member/<user_id>")
@login_required
def api_member(user_id):
    server_id = request.args.get("server_id") or _first_accessible_server(session["user"])
    if not server_id:
        return jsonify({"id": user_id, "name": None, "avatar": None})
    if not _is_mbl(session["user"]) and server_id not in (session["user"].get("server_roles") or {}):
        return jsonify({"id": user_id, "name": None, "avatar": None})
    member    = _cached_member(server_id, user_id) if server_id else None
    return jsonify({
        "id":     user_id,
        "name":   _member_name(member) if member else None,
        "avatar": _member_avatar(member, user_id),
    })

@app.route("/api/members/search")
@login_required
def api_members_search():
    from urllib.parse import quote
    q         = request.args.get("q", "").strip()
    user      = session["user"]
    server_id = request.args.get("server_id") or _first_accessible_server(user)
    if len(q) < 2 or not server_id:
        return jsonify([])
    if not _is_mbl(user) and server_id not in (user.get("server_roles") or {}):
        return jsonify([])

    # MBL searches the entire data set, not just members currently present in
    # the first guild.  This also finds users who left a server but still have
    # tickets, applications or moderation records in the system.
    if _is_mbl(user):
        matches: dict[str, dict] = {}

        def add_match(uid, display, source):
            uid = str(uid or "").strip()
            if not uid or not uid.isdigit():
                return
            entry = matches.setdefault(uid, {"id": uid, "display": "Unbekannt", "avatar": None, "sources": set()})
            if display and entry["display"] == "Unbekannt":
                entry["display"] = str(display)
            entry["sources"].add(source)

        # A numeric Discord ID is a useful direct lookup even if it has not
        # yet occurred in a display-name field.
        if q.isdigit():
            add_match(q, q, "Discord-ID")
        sources = (
            ("tickets", "creator_id", "creator_name", "Tickets"),
            ("applications", "creator_id", "creator_name", "Bewerbungen"),
            ("moderation_logs", "target_id", "target_name", "Moderation"),
            ("minecraft_names", "user_id", "mc_name", "Minecraft"),
            ("ticket_messages", "user_id", "user_name", "Ticket-Nachrichten"),
            ("application_messages", "user_id", "user_name", "Bewerbungs-Nachrichten"),
        )
        for table, id_column, name_column, source in sources:
            try:
                rows = (sb(table).select(f"{id_column},{name_column}")
                        .ilike(name_column, f"%{q}%").limit(20).execute().data or [])
                for row in rows:
                    add_match(row.get(id_column), row.get(name_column), source)
            except Exception as e:
                log.warning("[user_search] Datenbanksuche in %s fehlgeschlagen: %s", table, e)

        # Enrich historical matches from Discord where possible, without
        # dropping records whose Discord member object no longer exists.
        for entry in matches.values():
            for sid in _load_all_server_ids():
                member = _cached_member(sid, entry["id"])
                if member:
                    entry["display"] = _member_name(member, entry["display"])
                    entry["avatar"] = _member_avatar(member, entry["id"])
                    break
            entry["sources"] = sorted(entry["sources"])
        return jsonify(sorted(matches.values(), key=lambda item: item["display"].lower())[:20])

    encoded_q = quote(q, safe="")
    data = _bot_get(f"/guilds/{server_id}/members/search?query={encoded_q}&limit=12")
    if not isinstance(data, list):
        return jsonify([])
    return jsonify([{
        "id":      (m.get("user") or {}).get("id", ""),
        "display": _member_name(m),
        "avatar":  _member_avatar(m),
    } for m in data])

# ══════════════════════════════════════════════════════════════════════════════
# API: Debug (nur MBL)
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/debug/permissions")
@login_required
def api_debug_permissions():
    user = session["user"]
    if not _is_mbl(user):
        return jsonify({"error": "Nur für MBL zugänglich"}), 403

    server_roles = user.get("server_roles") or {}
    result       = {}

    for sid in _load_all_server_ids():
        user_role_set = {str(r) for r in server_roles.get(sid, [])}
        t_perms   = _load_ticket_server_perms(sid)
        mod_map   = _load_module_staff_map(sid)
        a_perms   = _load_app_server_perms(sid)
        g         = _cached_guild(sid)

        result[sid] = {
            "guild_name":     g.get("name", sid) if g else sid,
            "user_on_server": sid in server_roles,
            "user_roles":     list(user_role_set),
            "ticket": {
                "web_admin_role_ids": t_perms["web_admin_role_ids"],
                "user_is_web_admin":  bool(user_role_set & set(t_perms["web_admin_role_ids"])),
                "modules": {
                    name: {
                        "staff_role_ids": rids,
                        "user_is_staff":  bool(user_role_set & set(rids)),
                    }
                    for name, rids in mod_map.items()
                },
            },
            "application": {
                "web_admin_role_ids": a_perms["web_admin_role_ids"],
                "staff_role_ids":     a_perms["staff_role_ids"],
                "user_is_web_admin":  bool(user_role_set & set(a_perms["web_admin_role_ids"])),
                "user_is_staff":      bool(user_role_set & set(a_perms["staff_role_ids"])),
            },
        }

    return jsonify({
        "user_id":       user.get("id"),
        "username":      user.get("username"),
        "server_count":  len(server_roles),
        "servers":       result,
    })

@app.route("/api/debug/refresh_roles")
@login_required
def api_refresh_roles():
    user = session["user"]
    if not _is_mbl(user):
        return jsonify({"error": "Nur für MBL zugänglich"}), 403
    uid  = user.get("id", "")

    with _cache_lock:
        for sid in (user.get("server_roles") or {}):
            _member_cache.pop(f"{sid}:{uid}", None)
        _perm_cache.pop("all_server_ids", None)
        _guild_cache.clear()

    new_server_roles = _build_server_roles(uid)
    session["user"] = {
        **user,
        "server_roles":     new_server_roles,
        "_roles_loaded_at": time.time(),
    }
    _sync_dashboard_server_access(session["user"])
    session.modified = True

    return jsonify({
        "refreshed": True,
        "servers":   {
            sid: {"role_count": len(roles), "roles": roles}
            for sid, roles in new_server_roles.items()
        },
    })

@app.route("/api/debug/servers")
@login_required
def api_debug_servers():
    user = session["user"]
    if not _is_mbl(user):
        return jsonify({"error": "Nur für MBL zugänglich"}), 403
    uid  = user.get("id", "")

    # Cache leeren für frische Daten
    with _cache_lock:
        _perm_cache.pop("all_server_ids", None)
        for sid in (user.get("server_roles") or {}):
            _member_cache.pop(f"{sid}:{uid}", None)
            _guild_cache.pop(sid, None)

    all_ids = _load_all_server_ids()
    server_roles = user.get("server_roles") or {}
    bot_guilds = list(_runtime_guilds().values())
    if not bot_guilds and BOT_TOKEN:
        try:
            guilds = _bot_get("/users/@me/guilds")
            if isinstance(guilds, list):
                bot_guilds = [{"id": g.get("id"), "name": g.get("name"), "icon": g.get("icon")} for g in guilds]
        except Exception:
            pass

    return jsonify({
        "user_id": uid,
        "username": user.get("username"),
        "db_server_count": len(all_ids),
        "db_server_ids": all_ids,
        "session_server_count": len(server_roles),
        "session_server_ids": list(server_roles.keys()),
        "bot_guild_count": len(bot_guilds),
        "bot_guilds": bot_guilds,
    })

# ══════════════════════════════════════════════════════════════════════════════
# API: /api/user/profile – Komplettes Nutzer-Profil über alle Server
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/user/profile")
@login_required
def api_user_profile():
    user      = session["user"]
    target_id = request.args.get("user_id", "").strip()
    if not target_id:
        return jsonify({"error": "user_id fehlt"}), 400

    # Basis-Discord-Daten laden
    target_member = None
    target_user_data = {"id": target_id, "name": None, "avatar": None, "servers": []}

    all_server_ids = _load_all_server_ids()
    server_roles = user.get("server_roles") or {}
    accessible = set(server_roles.keys())
    if _is_mbl(user):
        accessible = set(all_server_ids)

    def set_historical_name(name) -> None:
        """Keep profiles useful when the person has already left Discord."""
        if name and not target_user_data.get("name"):
            target_user_data["name"] = str(name)

    for sid in all_server_ids:
        if sid not in accessible:
            continue
        member = _cached_member(sid, target_id)
        if member:
            if not target_member:
                target_member = member
                u = member.get("user", {})
                av = u.get("avatar")
                disc = int(u.get("discriminator") or 0) % 5
                target_user_data["name"] = member.get("nick") or u.get("global_name") or u.get("username", "Unbekannt")
                target_user_data["avatar"] = (
                    f"https://cdn.discordapp.com/avatars/{target_id}/{av}.png?size=128"
                    if av else f"https://cdn.discordapp.com/embed/avatars/{disc}.png"
                )
                target_user_data["username"] = u.get("username", "")
                target_user_data["global_name"] = u.get("global_name", "")
            g = _cached_guild(sid)
            roles_on_server = [str(r) for r in (member.get("roles") or []) if str(r) != sid]
            role_names = []
            guild_roles = _bot_get(f"/guilds/{sid}/roles") or []
            role_map = {str(r["id"]): r["name"] for r in guild_roles}
            for rid in roles_on_server:
                rn = role_map.get(rid)
                if rn and rn != "@everyone":
                    role_names.append(rn)
            target_user_data["servers"].append({
                "server_id":  sid,
                "server_name": g.get("name", sid) if g else sid,
                "server_icon": _guild_icon_url(g) if g else None,
                "nick":       member.get("nick"),
                "roles":      role_names[:15],
                "joined_at":  member.get("joined_at", "")[:10],
            })

    # ── Tickets (alle Server) ────────────────────────────────────────────────
    tickets_created = []
    tickets_participated = []
    try:
        for sid in accessible:
            # Erstellte Tickets
            rows = sb("tickets").select(
                "ticket_id,title,module,status,creator_id,creator_name,created_at,closed_at,server_id"
            ).eq("server_id", sid).eq("creator_id", target_id).execute().data or []
            for t in rows:
                set_historical_name(t.get("creator_name"))
                g = _cached_guild(sid)
                t["_server_name"] = g.get("name", sid) if g else sid
                tickets_created.append(t)
            # Hinzugefügte Tickets
            rows2 = sb("tickets").select(
                "ticket_id,title,module,status,creator_id,creator_name,added_users,created_at,server_id"
            ).eq("server_id", sid).not_.is_("added_users", "null").execute().data or []
            for t in rows2:
                added = t.get("added_users") or []
                if isinstance(added, str):
                    added = [a.strip() for a in added.split(",") if a.strip()]
                if target_id in added:
                    g = _cached_guild(sid)
                    t["_server_name"] = g.get("name", sid) if g else sid
                    tickets_participated.append(t)
    except Exception as e:
        log.error(f"[user_profile] tickets: {e}")

    # ── Bewerbungen (alle Server) ────────────────────────────────────────────
    applications = []
    try:
        for sid in accessible:
            rows = sb("applications").select(
                "app_id,creator_id,creator_name,minecraft_name,status,created_at,closed_at,server_id"
            ).eq("server_id", sid).eq("creator_id", target_id).execute().data or []
            for a in rows:
                set_historical_name(a.get("creator_name"))
                g = _cached_guild(sid)
                a["_server_name"] = g.get("name", sid) if g else sid
                applications.append(a)
    except Exception as e:
        log.error(f"[user_profile] applications: {e}")

    # ── Moderation (alle Server) ─────────────────────────────────────────────
    moderation = []
    try:
        for sid in accessible:
            rows = sb("moderation_logs").select(
                "id,server_id,action,target_id,target_name,moderator_id,moderator_name,reason,duration_seconds,until,created_at"
            ).eq("server_id", sid).eq("target_id", target_id).order("created_at", desc=True).limit(50).execute().data or []
            for m in rows:
                set_historical_name(m.get("target_name"))
                g = _cached_guild(sid)
                m["_server_name"] = g.get("name", sid) if g else sid
                moderation.append(m)
    except Exception as e:
        log.error(f"[user_profile] moderation: {e}")

    # Cross-server moderation is intentionally represented as aggregate data.
    # It allows MBL to recognise repeat offences without exposing the details
    # of actions from another server in the summary itself.
    system_moderation_summary = {
        "total_actions": len(moderation),
        "ban_count": sum(1 for row in moderation if str(row.get("action", "")).lower() == "ban"),
        "server_count": len({row.get("server_id") for row in moderation if row.get("server_id")}),
    }
    if _is_mbl(user):
        system_moderation_summary = {"total_actions": 0, "ban_count": 0, "server_count": 0}
        try:
            for sid in all_server_ids:
                rows = (sb("moderation_logs").select("action")
                        .eq("server_id", sid).eq("target_id", target_id).execute().data or [])
                if rows:
                    system_moderation_summary["server_count"] += 1
                    system_moderation_summary["total_actions"] += len(rows)
                    system_moderation_summary["ban_count"] += sum(
                        1 for row in rows if str(row.get("action", "")).lower() == "ban"
                    )
        except Exception as e:
            log.error(f"[user_profile] system moderation summary: {e}")

    activity_summary = {"ticket_messages": 0, "application_messages": 0}
    try:
        for sid in accessible:
            ticket_result = (sb("ticket_messages").select("id", count="exact")
                             .eq("server_id", sid).eq("user_id", target_id).execute())
            app_result = (sb("application_messages").select("id", count="exact")
                          .eq("server_id", sid).eq("user_id", target_id).execute())
            activity_summary["ticket_messages"] += ticket_result.count or 0
            activity_summary["application_messages"] += app_result.count or 0
    except Exception as e:
        log.error(f"[user_profile] activity summary: {e}")

    # ── Level (alle Server) ──────────────────────────────────────────────────
    levels = []
    try:
        for sid in accessible:
            row = sb("user_levels").select(
                "user_id,server_id,xp,level,messages,voice_minutes,reactions,updated_at"
            ).eq("user_id", target_id).eq("server_id", sid).execute().data
            if row:
                g = _cached_guild(sid)
                lvl = row[0]
                lvl["_server_name"] = g.get("name", sid) if g else sid
                levels.append(lvl)
    except Exception as e:
        log.error(f"[user_profile] levels: {e}")

    # ── Geburtstage ──────────────────────────────────────────────────────────
    birthdays = []
    try:
        for sid in accessible:
            row = sb("birthdays").select(
                "user_id,server_id,birthday"
            ).eq("user_id", target_id).eq("server_id", sid).execute().data
            if row:
                g = _cached_guild(sid)
                bday = row[0]
                bday["_server_name"] = g.get("name", sid) if g else sid
                birthdays.append(bday)
    except Exception as e:
        log.error(f"[user_profile] birthdays: {e}")

    # ── Minecraft-Namen ──────────────────────────────────────────────────────
    mc_names = []
    try:
        for sid in accessible:
            row = sb("minecraft_names").select(
                "user_id,server_id,mc_name,updated_at"
            ).eq("user_id", target_id).eq("server_id", sid).execute().data
            if row:
                g = _cached_guild(sid)
                mc = row[0]
                mc["minecraft_name"] = mc.pop("mc_name", "")
                mc["_server_name"] = g.get("name", sid) if g else sid
                mc_names.append(mc)
    except Exception as e:
        log.error(f"[user_profile] mc_names: {e}")

    target_user_data["tickets_created"]     = tickets_created
    target_user_data["tickets_participated"] = tickets_participated
    target_user_data["applications"]         = applications
    target_user_data["moderation"]           = moderation
    target_user_data["system_moderation_summary"] = system_moderation_summary
    target_user_data["activity_summary"]     = activity_summary
    target_user_data["levels"]               = levels
    target_user_data["birthdays"]            = birthdays
    target_user_data["mc_names"]             = mc_names

    return jsonify(target_user_data)

# ══════════════════════════════════════════════════════════════════════════════
# Error Handler
# ══════════════════════════════════════════════════════════════════════════════

@app.errorhandler(403)
def forbidden(e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Kein Zugriff"}), 403
    return render_template("error.html", code=403, title="Kein Zugriff",
                           icon="🚫", msg="Du hast keine Berechtigung."), 403

@app.errorhandler(404)
def not_found(e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Nicht gefunden"}), 404
    return render_template("error.html", code=404, title="Nicht gefunden",
                           icon="🔍", msg="Diese Seite existiert nicht."), 404


from .import_routes import register_import_routes
register_import_routes(app, login_required, _is_mbl, MBL_ID)

from .ticket_setup_routes import register_ticket_setup_routes
register_ticket_setup_routes(
    app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url,
)

from .cc_announcement_setup_routes import register_cc_announcement_setup_routes
register_cc_announcement_setup_routes(
    app, login_required, _is_mbl, _cached_guild, _guild_icon_url, _bot_get,
)

from .application_setup_routes import register_application_setup_routes
register_application_setup_routes(
    app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url,
)

from .voice_setup_routes import register_voice_setup_routes
register_voice_setup_routes(
    app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url,
)
from .voting_routes import register_voting_routes
register_voting_routes(
    app,
    auth_client_factory=_new_public_auth_client,
    discord_identity_from_supabase=_discord_identity_from_supabase_user,
    voting_auth_mode=VOTING_AUTH_MODE,
    web_base_url=WEB_BASE_URL,
)

from .legal_routes import register_legal_routes
register_legal_routes(app)

from .feature_setup_routes import register_feature_setup_routes
register_feature_setup_routes(
    app, login_required, _is_mbl, _bot_get, _cached_guild, _guild_icon_url,
)
from .feature_suggest_routes import register_feature_suggest_routes
register_feature_suggest_routes(
    app, login_required, get_bot=get_bot_instance)

from .open_api_routes import register_open_api_routes
register_open_api_routes(app)

from .wrapped_routes import register_wrapped_routes
register_wrapped_routes(
    app, login_required, service_sb, _is_mbl, _dashboard_access_rank,
    _load_all_server_ids, _cached_guild, log,
    lambda name, params: get_service_supabase().rpc(name, params),
)

from .editable_message_routes import register_editable_message_routes
register_editable_message_routes(app, login_required, _is_mbl, get_bot_instance, _bot_get, _cached_guild)

from .role_permission_routes import register_role_permission_routes
register_role_permission_routes(app, login_required, _is_mbl, _bot_get, _cached_guild)
