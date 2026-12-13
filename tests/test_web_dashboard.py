"""Regression tests for dashboard identity and guild presentation helpers."""

import os
import sys
from types import SimpleNamespace

import pytest


# app.py intentionally refuses to start without these production secrets.  The
# isolated tests only need syntactically valid values and never contact Discord
# or Supabase.
os.environ.setdefault("FLASK_SECRET_KEY", "test-dashboard-secret-key-32-chars!")
os.environ.setdefault("VOTER_SALT", "test-dashboard-voter-salt")

# A few isolated legacy tests install a tiny Supabase module double globally.
# Complete its RLS interface for import-only dashboard tests without replacing
# it, because those legacy tests resolve the double dynamically at runtime.
_loaded = sys.modules.get("bot.core.supabase_client")
if _loaded is not None and not hasattr(_loaded, "bind_user_access_token"):
    _loaded.bind_user_access_token = lambda _token: None
    _loaded.reset_user_access_token = lambda _markers: None
    _loaded.get_service_supabase = lambda: None
    _loaded.init_supabase = lambda *_args, **_kwargs: None

from bot.core.web_app.flask_app import app as web


def test_runtime_guild_metadata_precedes_rest_fallback():
    original = web.get_bot_instance()
    guild = SimpleNamespace(
        id=123,
        name="Insel Test",
        icon=SimpleNamespace(url="https://cdn.example.test/icon.png"),
    )
    try:
        web.set_bot_instance(SimpleNamespace(guilds=[guild]))
        assert web._runtime_guilds() == {
            "123": {
                "id": "123",
                "name": "Insel Test",
                "icon_url": "https://cdn.example.test/icon.png",
            }
        }
        assert web._cached_guild("123")["name"] == "Insel Test"
        assert web._guild_icon_url(web._cached_guild("123")) == "https://cdn.example.test/icon.png"
    finally:
        web.set_bot_instance(original)


def test_dashboard_uses_dedicated_secure_cookie_settings():
    assert web.app.config["SESSION_COOKIE_NAME"] == "insel_dashboard_session"
    assert web.app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert web.app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert web.app.config["PERMANENT_SESSION_LIFETIME"].days >= 1


def test_render_external_url_replaces_an_accidental_loopback_url(monkeypatch):
    monkeypatch.setenv("WEB_BASE_URL", "http://localhost:3000")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://discordinselbot.onrender.com/")

    assert web._resolve_web_base_url() == "https://discordinselbot.onrender.com"


def test_unreadable_rls_access_token_is_not_classified_as_a_logout(monkeypatch):
    class Query:
        def select(self, *_args):
            return self

        def eq(self, *_args):
            return self

        def limit(self, *_args):
            return self

        def execute(self):
            return SimpleNamespace(data=[{
                "discord_id": "discord-user",
                "supabase_user_id": "auth-user",
                "supabase_access_token": "ciphertext",
                "supabase_refresh_token": "ciphertext",
                "supabase_access_token_expires_at": "2099-01-01T00:00:00+00:00",
                "revoked_at": None,
            }])

    monkeypatch.setattr(web, "service_sb", lambda _table: Query())
    monkeypatch.setattr(web, "_decrypt_session_token", lambda _value: None)

    with pytest.raises(web.DashboardRlsTokenUnavailable):
        web._rls_access_token_for_session(
            "session-id", {"id": "discord-user", "auth_user_id": "auth-user"}
        )
