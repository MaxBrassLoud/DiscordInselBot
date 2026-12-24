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
    assert not permissions.role_grants("123", ["456"], "discord.event.erstellen")
    assert not role_access.setup_allowed({"id": "111"}, "123", "voice", lambda *_: False,
                                         lambda _: {"roles": ["456"]}, method="GET")


def test_full_bot_access_is_guild_scoped_and_cannot_edit_permissions(grants):
    grants["123"]["456"] = {permissions.ALL_BOT_PERMISSIONS}
    assert permissions.role_grants("123", ["456"], "discord.bewerbung.setup")
    assert permissions.role_grants("123", ["456"], "web.tickets.manage")
    assert not permissions.role_grants("124", ["456"], "web.tickets.manage")
    assert not permissions.role_grants("123", ["456"], "web.unknown")
    admin = lambda *_: False
    member = lambda _: {"roles": ["456"]}
    assert role_access.setup_allowed({"id": "111"}, "123", "applications", admin, member, method="POST")
    assert role_access.setup_allowed({"id": "111"}, "123", "rollen", admin, member, method="GET")
    assert not role_access.setup_allowed({"id": "111"}, "123", "role-permissions", admin, member, method="POST")
    assert "role-permissions" not in role_access.allowed_setup_features({"id": "111"}, "123", admin, member)


def test_catalog_keys_are_unique_and_cover_sensitive_actions():
    catalog = permissions.permission_catalog()
    keys = [key for group in catalog.values() for key in group]
    assert len(keys) == len(set(keys))
    assert {"discord.raid.moderation.add", "discord.ticket.manage", "discord.bewerbung.review",
            "discord.voice.panel.manage", "discord.cc_insel.setup", "discord.time.set",
            "web.setup.rollen.edit", "web.setup.applications.edit"} <= set(keys)
    assert not any(key.startswith("web.setup.role-permissions.") for key in keys)


def test_dashboard_manage_includes_view(grants):
    grants["123"]["456"] = {"web.tickets.manage"}
    assert permissions.role_grants("123", ["456"], "web.tickets.view")
    assert not permissions.role_grants("123", ["456"], "web.applications.view")


def test_default_rules_and_explicit_dashboard_overrides(grants):
    grants["123"].clear()
    key = "discord.moderation.warn"
    assert permissions.role_override("123", ["456"], key) is None
    assert permissions.role_grants("123", ["456"], key, default=True)
    assert not permissions.role_grants("123", ["456"], key, default=False)
    grants["123"]["456"] = {key}
    assert permissions.role_grants("123", ["456"], key, default=False)
    grants["123"]["789"] = {"deny:" + key}
    assert not permissions.role_grants("123", ["456", "789"], key, default=True)
    assert permissions.role_grants("124", ["789"], key, default=True)


def test_denial_overrides_full_access_and_setup_edit(grants):
    grants["123"]["456"] = {permissions.ALL_BOT_PERMISSIONS, "deny:web.setup.voice.edit"}
    admin = lambda *_: False
    member = lambda _: {"roles": ["456"]}
    assert role_access.setup_allowed({"id": "111"}, "123", "voice", admin, member, method="GET")
    assert not role_access.setup_allowed({"id": "111"}, "123", "voice", admin, member, method="POST")
    assert permissions.valid_override("deny:discord.moderation.warn")
    assert not permissions.valid_override("deny:unknown")
    assert not permissions.valid_override("deny:bot.all")


def test_original_discord_rule_is_used_until_web_override(grants):
    grants["123"].clear()
    ctx = interaction(command="moderation warn")
    assert has_command_rights(ctx, default=True)
    assert not has_command_rights(ctx, default=False)
    grants["123"]["456"] = {"deny:discord.moderation.warn"}
    assert not has_command_rights(ctx, default=True)
    grants["123"]["456"] = {"discord.moderation.warn"}
    assert has_command_rights(ctx, default=False)
    assert has_command_rights(interaction(command="moderation warn", admin=True), default=False)


def test_dashboard_uses_original_ticket_visibility_until_overridden(grants, monkeypatch):
    from bot.core.web_app.flask_app import app as dashboard
    grants["123"].clear()
    monkeypatch.setattr(dashboard, "_get_user_roles_for_server", lambda *_: {"456"})
    monkeypatch.setattr(dashboard, "_default_can_see_ticket", lambda user, ticket, guild: ticket["owner"])
    user = {"id": "111", "server_roles": {"123": ["456"]}}
    assert dashboard.can_see_ticket(user, {"owner": True}, "123")
    assert not dashboard.can_see_ticket(user, {"owner": False}, "123")
    grants["123"]["456"] = {"web.tickets.view"}
    assert dashboard.can_see_ticket(user, {"owner": False}, "123")
    grants["123"]["456"] = {"deny:web.tickets.view"}
    assert not dashboard.can_see_ticket(user, {"owner": True}, "123")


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
    assert client.put(endpoint, headers=headers, json={
        "role_id": "456", "permissions": [permissions.ALL_BOT_PERMISSIONS]}).status_code == 200
    assert client.put(endpoint, headers=headers, json={
        "role_id": "456", "permissions": [permissions.ALL_BOT_PERMISSIONS, "discord.event.erstellen"]}).status_code == 400
    assert client.put(endpoint, headers=headers, json={
        "role_id": "456", "permissions": ["deny:discord.event.erstellen"]}).status_code == 200
