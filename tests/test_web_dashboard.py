"""Regression tests for dashboard identity and guild presentation helpers."""

import os
import sys
from types import SimpleNamespace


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
