from types import SimpleNamespace

from bot.utils import role_assignment


def test_delegated_editor_cannot_assign_bot_or_higher_discord_roles(monkeypatch):
    roles = [
        {"id": "123", "position": 0, "permissions": "0"},
        {"id": "456", "position": 5, "permissions": "8"},
        {"id": "457", "position": 2, "permissions": "0"},
        {"id": "458", "position": 3, "permissions": "0"},
        {"id": "459", "position": 1, "permissions": "8"},
    ]
    def discord_get(path):
        return roles if path.endswith("/roles") else {"roles": ["456"]}
    monkeypatch.setattr(role_assignment, "_has_bot_grants", lambda guild, role: str(role) == "458")
    admin = lambda *_: False
    # A non-administrator with a role at position 5 and no Discord permission bits.
    roles[1]["permissions"] = "0"
    assert role_assignment.can_configure_role_from_api({"id": "111"}, "123", "457", discord_get, admin)
    assert not role_assignment.can_configure_role_from_api({"id": "111"}, "123", "458", discord_get, admin)
    assert not role_assignment.can_configure_role_from_api({"id": "111"}, "123", "459", discord_get, admin)
    assert not role_assignment.can_configure_role_from_api({"id": "111"}, "123", "123", discord_get, admin)


def test_role_selection_fails_closed_when_grants_cannot_be_loaded(monkeypatch):
    from bot.core import role_permissions
    def unavailable(*args, **kwargs):
        raise RuntimeError("unavailable")
    monkeypatch.setattr(role_permissions, "load_role_permissions", unavailable)
    assert role_assignment._has_bot_grants("123", "456")
