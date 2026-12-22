"""Interactive, private Discord presentation for a personal Wrapped."""

import discord

from .service import YearSummary


def _number(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _duration(seconds: int) -> str:
    hours, remainder = divmod(max(0, seconds), 3600)
    return f"{hours} Std. {remainder // 60} Min." if hours else f"{remainder // 60} Min."


def wrapped_page(summary: YearSummary, name: str, page: int) -> discord.Embed:
    busiest_days = sorted(
        summary.daily_activity,
        key=lambda day: (day.messages, day.voice_seconds, day.activity_date),
        reverse=True,
    )[:10]
    day_fields = tuple(
        (
            day.activity_date,
            f"💬 {_number(day.messages)} Nachrichten\n🎙️ {_duration(day.voice_seconds)} Voice",
        )
        for day in busiest_days
        if day.messages or day.voice_seconds
    ) or (("Noch keine Tageswerte", "Für dieses Jahr wurden noch keine Aktivitäten erfasst."),)
    pages = (
        ("🏝️ Dein Insel Wrapped", f"**{name}**, hier ist dein Jahr auf der Insel.",
         discord.Color.teal(), (
             ("💬 Nachrichten", _number(summary.messages)),
             ("🎙️ Voice-Zeit", _duration(summary.voice_seconds)),
             ("🗓️ Aktive Tage", _number(summary.active_days)),
         )),
        ("✨ Deine Interaktionen", "So hast du mit der Community interagiert.",
         discord.Color.gold(), (
             ("❤️ Reaktionen gegeben", _number(summary.reactions_given)),
             ("💌 Reaktionen erhalten", _number(summary.reactions_received)),
             ("🤖 Bot-Befehle", _number(summary.commands_used)),
             ("🖼️ Medien geteilt", _number(summary.attachments)),
         )),
        ("🎬 Deine Highlights", "Ein Blick auf deine weiteren Aktivitäten.",
         discord.Color.purple(), (
             ("📝 Wörter", _number(summary.message_words)),
             ("🔗 Links", _number(summary.links)),
             ("📺 Stream-Zeit", _duration(summary.stream_seconds)),
             ("📷 Video-Zeit", _duration(summary.video_seconds)),
         )),
        ("📅 Tagesübersicht", "Deine zehn aktivsten Tage mit Nachrichten und Voice-Zeit.",
         discord.Color.blue(), day_fields),
    )
    title, description, color, fields = pages[page]
    embed = discord.Embed(title=f"{title} · {summary.year}", description=description, color=color)
    for label, value in fields:
        embed.add_field(name=label, value=value, inline=True)
    embed.set_footer(text=f"Insel Wrapped · {page + 1} / {len(pages)}")
    return embed


class WrappedPages(discord.ui.View):
    def __init__(self, summary: YearSummary, user_id: int, name: str):
        super().__init__(timeout=180)
        self.summary = summary
        self.user_id = user_id
        self.name = name
        self.page = 0
        self.previous.disabled = True

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.user_id:
            return True
        await interaction.response.send_message("Dieses Wrapped gehört einer anderen Person.", ephemeral=True)
        return False

    async def _show(self, interaction: discord.Interaction):
        self.previous.disabled = self.page == 0
        self.next_page.disabled = self.page == 3
        await interaction.response.edit_message(
            embed=wrapped_page(self.summary, self.name, self.page), view=self
        )

    @discord.ui.button(label="Zurück", style=discord.ButtonStyle.secondary)
    async def previous(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        await self._show(interaction)

    @discord.ui.button(label="Weiter", style=discord.ButtonStyle.primary)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(3, self.page + 1)
        await self._show(interaction)
