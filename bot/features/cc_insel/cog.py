"""Slash-command setup for ticket notifications to cc-insel.de."""

import asyncio
from urllib.parse import urlparse

import discord
from discord import app_commands
from discord.ext import commands

from bot.features.cc_setup_link import send_setup_link
from bot.core.supabase_client import get_service_supabase
from bot.utils.permissions import has_command_rights


def _read_config(server_id: str) -> dict:
    result = (get_service_supabase().table("cc_insel_bridge_config").select("*")
              .eq("server_id", server_id).limit(1).execute())
    return result.data[0] if result.data else {}


def _save_config(data: dict) -> None:
    get_service_supabase().table("cc_insel_bridge_config").upsert(data, on_conflict="server_id").execute()


class CCInselSetupModal(discord.ui.Modal, title="cc-insel Ticket-Anbindung"):
    def __init__(self, server_id: int, config: dict):
        super().__init__()
        self.server_id = str(server_id)
        self.config = config
        self.endpoint = discord.ui.TextInput(
            label="HTTPS-Schnittstelle", default=config.get("endpoint_url") or "https://api.cc-insel.de/s26/dienst",
            max_length=300,
        )
        self.card = discord.ui.TextInput(
            label="Kartenkennung", default=config.get("card_code") or "s26", max_length=40,
        )
        self.service = discord.ui.TextInput(
            label="Dienstname", default=config.get("service_name") or "Inselbot", max_length=40,
        )
        self.secret = discord.ui.TextInput(
            label="Geheimnis (leer = beibehalten)", placeholder="Wird nach dem Speichern nicht angezeigt",
            required=False, max_length=4000,
        )
        mode = "test" if config.get("ticket_enabled") and config.get("test_mode") else (
            "aktiv" if config.get("ticket_enabled") else "aus"
        )
        self.mode = discord.ui.TextInput(
            label="Modus: aus, test oder aktiv", default=mode, max_length=5,
        )
        for field in (self.endpoint, self.card, self.service, self.secret, self.mode):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if (not interaction.guild_id or str(interaction.guild_id) != self.server_id
                or not has_command_rights(interaction, "discord.cc_insel.setup")):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        mode = self.mode.value.strip().casefold()
        endpoint = self.endpoint.value.strip().rstrip("/")
        parsed = urlparse(endpoint)
        if mode not in {"aus", "test", "aktiv"}:
            await interaction.response.send_message("❌ Modus muss `aus`, `test` oder `aktiv` sein.", ephemeral=True)
            return
        if parsed.scheme != "https" or not parsed.netloc:
            await interaction.response.send_message("❌ Bitte eine gültige HTTPS-Adresse eingeben.", ephemeral=True)
            return
        secret = self.secret.value if self.secret.value.strip() else self.config.get("signing_secret", "")
        if mode != "aus" and not secret:
            await interaction.response.send_message("❌ Vor dem Aktivieren muss das Geheimnis eingetragen werden.", ephemeral=True)
            return
        data = {
            "server_id": self.server_id,
            "ticket_enabled": mode != "aus",
            "test_mode": mode == "test",
            "endpoint_url": endpoint,
            "signing_secret": secret,
            "card_code": self.card.value.strip(),
            "service_name": self.service.value.strip(),
        }
        if not data["card_code"] or not data["service_name"]:
            await interaction.response.send_message("❌ Kartenkennung und Dienstname dürfen nicht leer sein.", ephemeral=True)
            return
        try:
            await asyncio.to_thread(_save_config, data)
        except Exception:
            await interaction.response.send_message("❌ Speichern fehlgeschlagen. Prüfe das Bot-Log.", ephemeral=True)
            return
        await interaction.response.send_message(f"✅ Ticket-Anbindung gespeichert. Modus: **{mode}**.", ephemeral=True)


class CCInselSetupCog(commands.Cog):
    cc_insel = app_commands.Group(name="cc_insel", description="Ticket-Anbindung an cc-insel.de")

    @cc_insel.command(name="setup", description="Richte die Ticket-Anbindung an cc-insel.de ein")
    async def cc_insel_setup(self, interaction: discord.Interaction) -> None:
        if not interaction.guild_id:
            await interaction.response.send_message("❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        try:
            config = await asyncio.to_thread(_read_config, str(interaction.guild_id))
        except Exception:
            await send_setup_link(interaction, path="cc-insel", title="cc-insel Ticket-Anbindung")
            return
        await interaction.response.send_modal(CCInselSetupModal(interaction.guild_id, config))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(CCInselSetupCog())
