"""Gemeinsame Darstellung der geführten Discord-Einrichtung."""

import os

import discord


def add_dashboard_button(view: discord.ui.View, feature: str, guild_id: str, row: int | None) -> None:
    base = os.getenv("WEB_BASE_URL", "").strip().rstrip("/")
    if base.startswith(("https://", "http://")):
        view.add_item(discord.ui.Button(
            label="Im Dashboard öffnen", row=row,
            url=f"{base}/dashboard/setup/{feature}?server_id={guild_id}",
        ))


def wizard_embed(system, step, total, title, description, fields=None, color=None):
    embed = discord.Embed(title=title, description=description, color=color or discord.Color.green())
    embed.set_author(name=f"{system} · Schritt {step} von {total}")
    for name, value, inline in fields or ():
        embed.add_field(name=name, value=value[:1024], inline=inline)
    return embed

