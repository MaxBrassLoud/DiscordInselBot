import os
import discord


def has_admin_rights(interaction: discord.Interaction) -> bool:
    """Check if user is admin or MBL."""
    user = getattr(interaction, "user", interaction)
    if getattr(getattr(user, "guild_permissions", None), "administrator", False):
        return True
    mbl_id = (os.getenv("MBL_DISCORD_ID") or os.getenv("MBL") or "").strip()
    if mbl_id and str(getattr(user, "id", "")) == mbl_id:
        return True
    return False


def has_command_rights(interaction: discord.Interaction, permission: str | None = None) -> bool:
    """Check a single registered command grant without granting admin rights."""
    from bot.core.role_permissions import role_grants

    if has_admin_rights(interaction):
        return True
    guild_id = getattr(interaction, "guild_id", None)
    user = getattr(interaction, "user", None)
    roles = getattr(user, "roles", None)
    if not guild_id or roles is None:
        return False
    if permission is None:
        command = getattr(interaction, "command", None)
        name = getattr(command, "qualified_name", "")
        permission = "discord." + name.replace(" ", ".")
    return role_grants(str(guild_id), (str(role.id) for role in roles), permission)


async def has_staff_role(member: discord.Member, role_ids: list[str]) -> bool:
    """Check if member has any of the given role IDs."""
    user_role_ids = [str(r.id) for r in member.roles]
    return any(rid in role_ids for rid in user_role_ids)
