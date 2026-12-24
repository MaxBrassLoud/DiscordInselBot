from types import SimpleNamespace

import pytest
from flask import Flask

from bot.core import role_permissions as permissions
from bot.core.web_app.flask_app import role_access, role_permission_routes
from bot.utils.permissions import has_command_rights


@pytest.fixture
def grants(monkeypatch):
    data = {"123": {"456": {"web.setup.voice.view", "discord.event.erstellen"},
                    "789": {"web.setup.events.edit"}}}
    monkeypatch.setattr(permissions, "load_role_permissions",
                        lambda guild_id, **kwargs: data.get(str(guild_id), {}))
    monkeypatch.setattr(role_access, "load_role_permissions",
                        lambda guild_id, **kwargs: data.get(str(guild_id), {}))
    monkeypatch.setenv("MBL", "999")
    monkeypatch.delenv("MBL_DISCORD_ID", raising=False)
    return data


def interaction(guild="123", role="456", command="event erstellen", admin=False, uid="111"):
    return SimpleNamespace(
        guild_id=int(guild),
        user=SimpleNamespace(id=int(uid), roles=[SimpleNamespace(id=int(role))],
                             guild_permissions=SimpleNamespace(administrator=admin)),
        command=SimpleNamespace(qualified_name=command),
    )


def test_command_grants_are_scoped_to_guild_and_command(grants):
    assert has_command_rights(interaction())
    assert not has_command_rights(interaction(command="event edit"))
    assert not has_command_rights(interaction(guild="124"))
    assert not has_command_rights(interaction(role="789"))
    assert has_command_rights(interaction(admin=True, command="anything"))
    assert has_command_rights(interaction(uid="999", command="anything"))
    assert not has_command_rights(interaction(), "discord.unknown.command")


def test_setup_view_edit_and_admin_only(grants):
    app = Flask(__name__)
    bot_get = lambda path: {"roles": ["456"]} if path.endswith("/111") else None
    admin = lambda user, guild: user["id"] == "999"
    user = {"id": "111"}
    assert role_access.setup_allowed(user, "123", "voice", admin, bot_get, method="GET")
    assert not role_access.setup_allowed(user, "123", "voice", admin, bot_get, method="POST")
    assert not role_access.setup_allowed(user, "123", "events", admin, bot_get, method="GET")
    assert not role_access.setup_allowed(user, "123", "role-permissions", admin, bot_get, method="GET")
    assert role_access.setup_allowed({"id": "999"}, "123", "role-permissions", admin, bot_get, method="PUT")
    assert role_access.allowed_setup_features(user, "123", admin, bot_get) == {"voice"}
    assert not role_access.setup_allowed(user, "124", "voice", admin, lambda _: None, method="GET")


def test_edit_implies_view_and_everyone_is_guild_scoped(grants):
    grants["123"]["123"] = {"web.setup.events.edit"}
    assert permissions.role_grants("123", [], "web.setup.events.edit")
    assert not permissions.role_grants("124", [], "web.setup.events.edit")
    bot_get = lambda _: {"roles": []}
    assert role_access.setup_allowed({"id": "111"}, "123", "events",
                                     lambda *_: False, bot_get, method="GET")
    assert role_access.setup_allowed({"id": "111"}, "123", "events",
                                     lambda *_: False, bot_get, method="POST")


def test_storage_failure_denies_delegation(monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(permissions, "load_role_permissions", fail)
    monkeypatch.setattr(role_access, "load_role_permissions", fail)
    assert not permissions.role_grants("123", ["456"], "discord.event.erstellen")
    assert not role_access.setup_allowed({"id": "111"}, "123", "voice", lambda *_: False,
                                         lambda _: {"roles": ["456"]}, method="GET")


def test_editor_requires_admin_csrf_and_valid_guild_role(monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test-only-secret"
    saved = []
    monkeypatch.setattr(role_permission_routes, "_discord_admin_on_server",
                        lambda user, guild, *args: user["id"] == "999" and guild == "123")
    monkeypatch.setattr(role_permission_routes, "load_role_permissions", lambda *a, **k: {})
    monkeypatch.setattr(role_permission_routes, "save_role_permissions", lambda *a: saved.append(a))

    def login_required(fn):
        return fn
    role_permission_routes.register_role_permission_routes(
        app, login_required, lambda _: False,
        lambda path: [{"id": "456", "name": "Staff"}], lambda _: {})
    client = app.test_client()
    with client.session_transaction() as session:
        session["user"] = {"id": "111"}
    endpoint = "/api/setup/role-permissions/123"
    assert client.get(endpoint).status_code == 403
    with client.session_transaction() as session:
        session["user"] = {"id": "999"}
        session["_role_permissions_csrf"] = "token"
    assert client.put(endpoint, json={"role_id": "456", "permissions": []}).status_code == 403
    headers = {"X-Role-CSRF": "token"}
    assert client.put(endpoint, headers=headers, json={"role_id": "999", "permissions": []}).status_code == 400
    assert client.put(endpoint, headers=headers, json={"role_id": "456", "permissions": ["admin"]}).status_code == 400
    assert client.put(endpoint, headers=headers, json={
        "role_id": "456", "permissions": ["discord.event.erstellen"]}).status_code == 200
    assert saved == [("123", "456", ["discord.event.erstellen"], "999")]
