"""Authorization shared by the setup editors and the role-management page."""
from flask import request

from bot.core.role_permissions import ADMIN_ONLY_SETUP, SETUP_FEATURES, load_role_permissions


def setup_feature_from_path(path: str) -> str | None:
    parts = path.strip("/").split("/")
    if len(parts) >= 3 and parts[:2] in (["api", "setup"], ["dashboard", "setup"]):
        return parts[2] if parts[2] in SETUP_FEATURES else None
    return None


def verified_roles(user, guild_id, bot_get):
    """Use Discord membership for delegated setup access, never client input."""
    uid = str(user.get("id") or "")
    if not uid.isdigit() or not str(guild_id).isdigit():
        return set()
    member = bot_get(f"/guilds/{guild_id}/members/{uid}")
    if not isinstance(member, dict) or not isinstance(member.get("roles"), list):
        return set()
    return {str(guild_id), *(str(role) for role in member["roles"])}


def allowed_setup_features(user, guild_id, admin_check, bot_get):
    if admin_check(user, guild_id):
        return set(SETUP_FEATURES)
    roles = verified_roles(user, guild_id, bot_get)
    if not roles:
        return set()
    try:
        grants = load_role_permissions(guild_id)
    except Exception:
        return set()
    keys = set().union(*(grants.get(role, set()) for role in roles))
    return {feature for feature in SETUP_FEATURES if feature not in ADMIN_ONLY_SETUP
            and any(f"web.setup.{feature}.{action}" in keys for action in ("view", "edit"))}


def setup_allowed(user, guild_id, feature, admin_check, bot_get, *, method=None):
    if not guild_id:
        return False
    if admin_check(user, guild_id):
        return True
    if feature not in SETUP_FEATURES or feature in ADMIN_ONLY_SETUP:
        return False
    roles = verified_roles(user, guild_id, bot_get)
    if not roles:
        return False
    try:
        grants = load_role_permissions(guild_id)
    except Exception:
        return False
    keys = set().union(*(grants.get(role, set()) for role in roles))
    action = "view" if (method or request.method) in {"GET", "HEAD", "OPTIONS"} else "edit"
    return f"web.setup.{feature}.{action}" in keys or f"web.setup.{feature}.edit" in keys


def shared_setup_access(user, guild_id, admin_check, bot_get):
    """Read-only Discord role/channel metadata for an authorized editor."""
    return bool(allowed_setup_features(user, guild_id, admin_check, bot_get))
