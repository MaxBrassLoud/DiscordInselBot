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


def test_member_search_uses_minecraft_schema_and_keeps_other_sources(monkeypatch):
    class Query:
        def __init__(self, table):
            self.table = table

        def select(self, columns):
            if self.table == "minecraft_names":
                assert columns == "user_id,mc_name"
            return self

        def ilike(self, column, pattern):
            if self.table == "minecraft_names":
                assert (column, pattern) == ("mc_name", "%Steve%")
            return self

        def limit(self, _limit):
            return self

        def execute(self):
            if self.table == "tickets":
                raise RuntimeError("unavailable")
            data = [{"user_id": "123", "mc_name": "Steve"}] if self.table == "minecraft_names" else []
            return SimpleNamespace(data=data)

    monkeypatch.setattr(web, "sb", Query)
    monkeypatch.setattr(web, "_is_mbl", lambda _user: True)
    monkeypatch.setattr(web, "_load_all_server_ids", lambda: [])
    with web.app.test_request_context("/api/members/search?q=Steve&server_id=1"):
        web.session["user"] = {"id": "owner"}
        result = web.api_members_search().get_json()
    assert result == [{"id": "123", "display": "Steve", "avatar": None, "sources": ["Minecraft"]}]


def test_profile_maps_minecraft_columns_to_response(monkeypatch):
    class Query:
        def __init__(self, table):
            self.table = table

        def select(self, columns, **_kwargs):
            if self.table == "minecraft_names":
                assert columns == "user_id,server_id,mc_name,updated_at"
            return self

        def __getattr__(self, _name):
            return lambda *_args, **_kwargs: self

        @property
        def not_(self):
            return self

        def execute(self):
            data = [{"user_id": "123", "server_id": "1", "mc_name": "Steve", "updated_at": "2026-12-15"}] if self.table == "minecraft_names" else []
            return SimpleNamespace(data=data, count=0)

    monkeypatch.setattr(web, "sb", Query)
    monkeypatch.setattr(web, "_is_mbl", lambda _user: False)
    monkeypatch.setattr(web, "_load_all_server_ids", lambda: ["1"])
    monkeypatch.setattr(web, "_cached_member", lambda *_args: None)
    monkeypatch.setattr(web, "_cached_guild", lambda *_args: {"name": "Insel"})
    with web.app.test_request_context("/api/user/profile?user_id=123"):
        web.session["user"] = {"id": "456", "server_roles": {"1": []}}
        result = web.api_user_profile().get_json()
    assert result["mc_names"] == [{"user_id": "123", "server_id": "1", "minecraft_name": "Steve", "updated_at": "2026-12-15", "_server_name": "Insel"}]


@pytest.fixture(autouse=True)
def clear_dashboard_caches():
    """Keep cache behaviour tests isolated from other dashboard tests."""
    with web._cache_lock:
        web._member_cache.clear()
        web._guild_cache.clear()
        web._perm_cache.clear()
        web._discord_response_cache.clear()
        web._invalid_guilds.clear()
    with web._discord_inflight_lock:
        web._discord_inflight.clear()
    with web._discord_rest_lock:
        web._discord_rate_limit_until = 0.0
    yield
    with web._cache_lock:
        web._member_cache.clear()
        web._guild_cache.clear()
        web._perm_cache.clear()
        web._discord_response_cache.clear()
        web._invalid_guilds.clear()
    with web._discord_rest_lock:
        web._discord_rate_limit_until = 0.0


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


def test_server_id_load_skips_discord_rest_when_gateway_is_ready(monkeypatch):
    class EmptyQuery:
        def select(self, *_args):
            return self

        def execute(self):
            return SimpleNamespace(data=[])

    monkeypatch.setattr(web, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(web, "_runtime_guilds", lambda: {"123": {"id": "123", "name": "Insel"}})
    monkeypatch.setattr(web, "service_sb", lambda _table: EmptyQuery())
    monkeypatch.setattr(
        web,
        "_bot_get",
        lambda _path: pytest.fail("Discord REST darf bei vorhandenem Gateway-Cache nicht laufen"),
    )

    assert web._load_all_server_ids() == ["123"]


def test_member_roles_are_reused_across_repeated_authorization_checks(monkeypatch):
    calls = []

    monkeypatch.setattr(web, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(web, "_load_all_server_ids", lambda: ["123"])
    monkeypatch.setattr(web, "_cached_guild", lambda _guild_id: {"id": "123"})

    def fake_bot_get(path):
        calls.append(path)
        return {"roles": ["role-1"]}

    monkeypatch.setattr(web, "_bot_get", fake_bot_get)

    assert web._build_server_roles("456") == {"123": ["role-1"]}
    assert web._build_server_roles("456") == {"123": ["role-1"]}
    assert calls == ["/guilds/123/members/456"]


def test_bot_get_caches_stable_role_responses_and_negative_member_lookups(monkeypatch):
    class Response:
        status_code = 200
        ok = True
        text = ""
        headers = {}

        @staticmethod
        def json():
            return [{"id": "role-1", "name": "Admin"}]

    role_requests = []
    monkeypatch.setattr(web, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(web._http, "get", lambda *_args, **_kwargs: role_requests.append(1) or Response())

    assert web._bot_get("/guilds/123/roles") == [{"id": "role-1", "name": "Admin"}]
    assert web._bot_get("/guilds/123/roles") == [{"id": "role-1", "name": "Admin"}]
    assert role_requests == [1]

    class NotFoundResponse:
        status_code = 404
        ok = False
        text = "Unknown Member"
        headers = {}

        @staticmethod
        def json():
            return {"message": "Unknown Member"}

    monkeypatch.setattr(web._http, "get", lambda *_args, **_kwargs: NotFoundResponse())
    assert web._bot_get("/guilds/123/members/456") is None
    assert "123" not in web._invalid_guilds


def test_bot_get_retries_after_discord_rate_limit(monkeypatch):
    class RateLimitedResponse:
        status_code = 429
        ok = False
        text = "rate limited"
        headers = {}

        @staticmethod
        def json():
            return {"retry_after": 0.2}

    class SuccessResponse:
        status_code = 200
        ok = True
        text = ""
        headers = {}

        @staticmethod
        def json():
            return {"id": "bot-user"}

    responses = iter([RateLimitedResponse(), SuccessResponse()])
    sleeps = []
    monkeypatch.setattr(web, "BOT_TOKEN", "bot-token")
    monkeypatch.setattr(web._http, "get", lambda *_args, **_kwargs: next(responses))
    monkeypatch.setattr(web.time, "sleep", sleeps.append)

    assert web._bot_get("/users/@me") == {"id": "bot-user"}
    assert sleeps and sleeps[0] >= 0.2


def test_dashboard_uses_dedicated_secure_cookie_settings():
    assert web.app.config["SESSION_COOKIE_NAME"] == "insel_dashboard_session"
    assert web.app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert web.app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert web.app.config["PERMANENT_SESSION_LIFETIME"].days >= 1


def test_feature_board_sidebar_link_is_only_rendered_for_mbl():
    user = {
        "id": "owner", "username": "owner", "display_name": "Owner",
        "avatar": "https://cdn.example.test/avatar.png",
    }
    contexts = (
        ("dashboard.html", {
            "user": user, "active_tab": "tickets", "server_id": "guild-1",
            "moderation_access": False,
        }),
        ("user_profile.html", {"user": user, "moderation_access": False}),
        ("overview.html", {
            "user": user, "server_id": "guild-1", "moderation_access": False,
        }),
    )
    for template_name, context in contexts:
        with web.app.test_request_context("/dashboard"):
            owner_html = web.render_template(template_name, **context, is_mbl=True)
            other_html = web.render_template(template_name, **context, is_mbl=False)
        assert 'href="/dashboard/features"' in owner_html
        assert 'href="/dashboard/features"' not in other_html


def test_favicon_is_available_at_the_browser_default_url():
    response = web.app.test_client().get("/favicon.ico")

    assert response.status_code == 200
    assert response.mimetype == "image/x-icon"
    assert response.data[:4] == b"\x00\x00\x01\x00"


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
