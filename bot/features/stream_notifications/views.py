"""Persistent accept/decline controls for a linked streamer's opt-in DM."""
from __future__ import annotations

import asyncio

import discord

from bot.utils.logger import get_logger

logger = get_logger("stream_notifications.views")


class InvitationView(discord.ui.View):
    """Account-specific IDs make the view restorable after a bot restart."""

    def __init__(self, account_id: int, manager, bot: discord.Client):
        super().__init__(timeout=None)
        self.account_id = int(account_id)
        self.manager = manager
        self.bot = bot

        accept = discord.ui.Button(
            label="Annehmen",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id=f"stream-notifier:accept:{self.account_id}",
        )
        accept.callback = self._on_accept
        self.add_item(accept)

        decline = discord.ui.Button(
            label="Ablehnen",
            emoji="❌",
            style=discord.ButtonStyle.danger,
            custom_id=f"stream-notifier:decline:{self.account_id}",
        )
        decline.callback = self._on_decline
        self.add_item(decline)

    async def _on_accept(self, interaction: discord.Interaction) -> None:
        await self._handle(interaction, accepted=True)

    async def _on_decline(self, interaction: discord.Interaction) -> None:
        await self._handle(interaction, accepted=False)

    async def _handle(self, interaction: discord.Interaction, *, accepted: bool) -> None:
        try:
            await interaction.response.defer(ephemeral=True)
        except discord.HTTPException:
            return

        account = await asyncio.to_thread(self.manager.get_account, self.account_id)
        if not account:
            await interaction.followup.send("Diese Einladung existiert nicht mehr.", ephemeral=True)
            return
        if str(account.get("discord_user_id")) != str(interaction.user.id):
            await interaction.followup.send("Diese Einladung gehört nicht dir.", ephemeral=True)
            return
        if account.get("invitation_status") != "pending":
            await interaction.followup.send("Diese Einladung wurde bereits bearbeitet.", ephemeral=True)
            return
        if await asyncio.to_thread(self.manager.is_expired, account):
            await asyncio.to_thread(self.manager.update_account, self.account_id, {
                "invitation_status": "expired",
                "invitation_token": None,
            })
            await interaction.followup.send(
                "Diese Einladung ist abgelaufen. Bitte das Team um eine neue.", ephemeral=True
            )
            return

        if accepted:
            await self._accept(interaction, account)
        else:
            await self._decline(interaction, account)

    async def _accept(self, interaction: discord.Interaction, account: dict) -> None:
        from .service import activate_account

        try:
            # Persist acceptance before assigning roles. If the bot restarts in
            # between, the account remains valid and will be reconciled later.
            await asyncio.to_thread(self.manager.update_account, self.account_id, {
                "invitation_status": "accepted",
                "invitation_token": None,
            })
            active_account = await asyncio.to_thread(self.manager.get_account, self.account_id)
            ok = await activate_account(self.bot, active_account or account)
            await asyncio.to_thread(self.manager.update_account, self.account_id, {
                "streamer_role_given": bool(ok and (active_account or account).get("alert_enabled")),
            })
            mode = (
                "Die Streamer-Rolle wurde eingerichtet; Live-Alerts werden für deinen Kanal gesendet."
                if account.get("alert_enabled") is not False
                else "Bei einem Live-Stream erhältst du die konfigurierte Live-Rolle."
            )
            await interaction.followup.send(
                f"✅ Du bist für **{account.get('account_name') or account['account_id']}** eingetragen.\n\n{mode}",
                ephemeral=True,
            )
            await self._notify_team(account, accepted=True)
        except Exception as exc:
            logger.exception("[invitation] Annahme von %s fehlgeschlagen", self.account_id)
            await interaction.followup.send(
                "Die Einladung wurde angenommen, aber die Rollen konnten nicht vollständig gesetzt werden. "
                "Das Team wurde informiert.",
                ephemeral=True,
            )
            await self._notify_team(account, accepted=True, error=str(exc))

    async def _decline(self, interaction: discord.Interaction, account: dict) -> None:
        await asyncio.to_thread(self.manager.update_account, self.account_id, {
            "invitation_status": "declined",
            "invitation_token": None,
        })
        await interaction.followup.send(
            "Die Einladung wurde abgelehnt. Das Team wurde informiert.", ephemeral=True
        )
        await self._notify_team(account, accepted=False)

    async def _notify_team(
        self, account: dict, *, accepted: bool, error: str | None = None
    ) -> None:
        try:
            config = await asyncio.to_thread(self.manager.get_config, str(account["guild_id"]))
            channel_id = config.get("log_channel_id")
            guild = self.bot.get_guild(int(account["guild_id"]))
            channel = guild.get_channel(int(channel_id)) if guild and channel_id else None
            if not channel or not hasattr(channel, "send"):
                return
            result = "angenommen" if accepted else "abgelehnt"
            emoji = "✅" if accepted else "❌"
            suffix = f"\nRollenfehler: `{error[:300]}`" if error else ""
            await channel.send(
                f"{emoji} Stream-Einladung für **{account.get('account_name') or account['account_id']}** "
                f"wurde von <@{account['discord_user_id']}> {result}.{suffix}",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except Exception as exc:
            logger.debug("[invitation] Team-Log fehlgeschlagen: %s", exc)
