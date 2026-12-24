"""Prevent delegated role editors from assigning Discord privileges they lack."""


def _has_bot_grants(guild_id, role_id) -> bool:
    from bot.core.role_permissions import load_role_permissions
    try:
        return bool(load_role_permissions(str(guild_id), fresh=True).get(str(role_id)))
    except Exception:
        return True


def can_configure_role(member, role) -> bool:
    if not member or not role or role.is_default() or role.managed:
        return False
    from bot.utils.permissions import has_admin_rights
    if has_admin_rights(member):
        return True
    if _has_bot_grants(member.guild.id, role.id):
        return False
    return (role < member.top_role
            and not (role.permissions.value & ~member.guild_permissions.value))


def can_configure_role_from_api(user, guild_id, role_id, bot_get, is_admin) -> bool:
    if is_admin(user, guild_id):
        return True
    if not str(role_id).isdigit() or str(role_id) == str(guild_id):
        return False
    if _has_bot_grants(guild_id, role_id):
        return False
    member = bot_get(f"/guilds/{guild_id}/members/{user.get('id', '')}")
    roles = bot_get(f"/guilds/{guild_id}/roles")
    if not isinstance(member, dict) or not isinstance(roles, list):
        return False
    by_id = {str(role["id"]): role for role in roles}
    target = by_id.get(str(role_id))
    if not target or target.get("managed"):
        return False
    own = {str(guild_id), *(str(r) for r in member.get("roles", []))}
    own_roles = [by_id[r] for r in own if r in by_id]
    if not own_roles:
        return False
    permissions = 0
    for role in own_roles:
        permissions |= int(role.get("permissions", 0))
    return (int(target.get("position", 0)) < max(int(r.get("position", 0)) for r in own_roles)
            and not (int(target.get("permissions", 0)) & ~permissions))
