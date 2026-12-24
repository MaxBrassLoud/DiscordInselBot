"""Discord entry point for the two independent CC setup pages."""

from __future__ import annotations

import os

import discord

from bot.utils.permissions import has_command_rights


async def send_setup_link(interaction: discord.Interaction, *, path: str, title: str) -> None:
    if not interaction.guild_id:
        await interaction.response.send_message("❌ Dieser Befehl funktioniert nur auf einem Server.", ephemeral=True)
        return
    permission = {"cc-insel": "discord.cc_insel.setup",
                  "cc-announcements": "discord.cc_ankuendigungen.setup"}.get(path)
    if not permission or not has_command_rights(interaction, permission):
        await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
        return

    web_base_url = os.getenv("WEB_BASE_URL", "").strip().rstrip("/")
    if not web_base_url.startswith(("https://", "http://")):
        await interaction.response.send_message(
            "❌ WEB_BASE_URL ist noch nicht konfiguriert.", ephemeral=True,
        )
        return

    url = f"{web_base_url}/dashboard/setup/{path}?server_id={interaction.guild_id}"
    view = discord.ui.View(timeout=300)
    view.add_item(discord.ui.Button(label="Setup öffnen", emoji="🌐", url=url))
    await interaction.response.send_message(
        f"**{title}**\nÖffne das Setup, um die Werte für diesen Server einzutragen oder zu ändern.",
        view=view,
        ephemeral=True,
    )
