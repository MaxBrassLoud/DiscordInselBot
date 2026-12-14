"""Regression test for server-side voting authorization.

The web application reads configuration at import time.  Run this test in a
fresh interpreter so it cannot interfere with the existing Discord test fakes.
"""

import os
import subprocess
import sys


def test_voter_allow_list_and_guild_membership_are_enforced():
    code = """
from bot.core.web_app.flask_app import voting_routes

voting_routes._get_guild_member = lambda *_: None
assert not voting_routes._is_allowed_voter({'allowed_users': 'ALL', 'server_id': '123'}, '456')

voting_routes._get_guild_member = lambda *_: {'user': {'id': '456'}}
assert not voting_routes._is_allowed_voter({'allowed_users': '111,222', 'server_id': '123'}, '456')
assert voting_routes._is_allowed_voter({'allowed_users': '111,222', 'server_id': '123'}, '222')
"""
    env = os.environ | {"VOTER_SALT": "test-salt-that-is-not-used-in-production"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_voting_supabase_pkce_uses_provider_identity_and_keeps_tokens_server_side():
    """The public voting route must not fall back to mutable profile metadata."""
    code = r'''
from flask import Flask
from bot.core.web_app.flask_app import voting_routes
import bot.core.supabase_client as supabase_client


class Obj:
    def __init__(self, **values):
        self.__dict__.update(values)


class Result:
    def __init__(self, data):
        self.data = data


class Query:
    def __init__(self, table, voting):
        self.table_name = table
        self.voting = voting
        self.filters = {}

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters[key] = value
        return self

    def execute(self):
        if self.table_name == "votings" and self.filters.get("id") == "vote-1":
            return Result([self.voting])
        return Result([])


class FakeSupabase:
    def __init__(self):
        self.voting = {
            "id": "vote-1", "title": "Sichere Abstimmung", "description": "",
            "is_active": True, "server_id": "guild-1", "allowed_users": "ALL",
        }

    def table(self, name):
        return Query(name, self.voting)


calls = []


class FakeAuth:
    _storage_key = "fake-auth"

    def __init__(self):
        self._storage = Obj(get_item=lambda key: "pkce-verifier" if key.endswith("code-verifier") else None)

    def sign_in_with_oauth(self, credentials):
        calls.append(("start", credentials))
        return Obj(url="https://supabase.example/auth")

    def exchange_code_for_session(self, payload):
        calls.append(("exchange", payload))
        return Obj(session=Obj(access_token="access-token-that-must-not-reach-the-cookie"))

    def get_user(self, token):
        assert token == "access-token-that-must-not-reach-the-cookie"
        return Obj(user=Obj(
            id="auth-user-1",
            # The provider identity is authoritative.  user_metadata below
            # deliberately contains a different Discord ID.
            identities=[Obj(provider="discord", identity_data={
                "provider_id": "discord-42", "global_name": "Sicherer Nutzer",
            })],
            user_metadata={"provider_id": "attacker-controlled-id"},
        ))


class FakeClient:
    def __init__(self):
        self.auth = FakeAuth()


fake_supabase = FakeSupabase()
supabase_client.get_supabase = lambda: fake_supabase
voting_routes._get_guild_member = lambda guild_id, user_id: (
    {"user": {"id": user_id}} if guild_id == "guild-1" and user_id == "discord-42" else None
)

app = Flask(__name__)
app.config.update(TESTING=True, SECRET_KEY="test-secret")
voting_routes.register_voting_routes(
    app,
    auth_client_factory=FakeClient,
    voting_auth_mode="supabase",
    web_base_url="https://insel.example",
)
client = app.test_client()

start = client.get("/vote/vote-1/login")
assert start.status_code == 200
assert b"https://supabase.example/auth" in start.data
assert calls[0][1]["options"]["redirect_to"] == "https://insel.example/vote/callback"
with client.session_transaction() as browser_session:
    assert browser_session["vote_supabase_auth"]["pkce_verifier"] == "pkce-verifier"

callback = client.get("/vote/callback?code=single-use-code")
assert callback.status_code == 302
assert callback.headers["Location"].endswith("/vote/vote-1")
assert calls[1] == ("exchange", {"auth_code": "single-use-code", "code_verifier": "pkce-verifier"})
with client.session_transaction() as browser_session:
    voter = browser_session["voter_vote-1"]
    assert voter["user_id"] == "discord-42"
    assert voter["auth_user_id"] == "auth-user-1"
    assert "access-token-that-must-not-reach-the-cookie" not in repr(dict(browser_session))
    assert "vote_supabase_auth" not in browser_session

# A validated dashboard Supabase session avoids a second provider redirect.
dashboard_client = app.test_client()
with dashboard_client.session_transaction() as browser_session:
    browser_session["dashboard_session_id"] = "validated-by-the-main-app"
    browser_session["user"] = {
        "id": "discord-42", "username": "Dashboard", "display_name": "Dashboard Nutzer",
        "avatar": "https://cdn.example/avatar.png", "auth_user_id": "auth-user-1",
    }
reused = dashboard_client.get("/vote/vote-1/login")
assert reused.status_code == 302
assert reused.headers["Location"].endswith("/vote/vote-1")
assert len(calls) == 2
with dashboard_client.session_transaction() as browser_session:
    assert browser_session["voter_vote-1"]["user_id"] == "discord-42"
'''
    env = os.environ | {"VOTER_SALT": "test-salt-that-is-not-used-in-production"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
