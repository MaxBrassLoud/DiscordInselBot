"""Create and update staff-managed Discord embed messages."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

from bot.features.editable_messages.content import build_segment, render_text
from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger

logger = get_logger("editable_messages")
STAFF_ROLE_MARKERS = ("mod", "dev", "admin")
EMBED_COLORS = {
    "Blau": 0x3498DB,
    "Grün": 0x2ECC71,
    "Rot": 0xE74C3C,
    "Gold": 0xF1C40F,
    "Lila": 0x9B59B6,
    "Grau": 0x95A5A6,
    "Türkis": 0x1ABC9C,
}


def _can_manage_named_messages(interaction: discord.Interaction, permission=None) -> bool:
    from bot.utils.permissions import has_command_rights
    user = interaction.user
    if not isinstance(user, discord.Member):
        return False
    if has_command_rights(interaction, permission):
        return True
    if user.guild_permissions.administrator or user.guild_permissions.manage_messages:
        return True
    if str(user.id) == str(os.getenv("MBL")):
        return True
    return any(
        marker in role.name.casefold()
        for role in user.roles
        for marker in STAFF_ROLE_MARKERS
    )


def _get_message_record(guild_id: int, record_id: int) -> dict | None:
    result = (
        get_service_supabase().table("editable_messages")
        .select("id,guild_id,channel_id,message_id,embed_data")
        .eq("guild_id", str(guild_id))
        .eq("id", record_id)
        .limit(1)
        .execute()
    )
    return result.data[0] if result.data else None


def _build_embed(data: dict, record_id: int | None = None) -> discord.Embed:
    color = discord.Color(int(data.get("color", EMBED_COLORS["Blau"])))
    embed = discord.Embed(
        title=data.get("title") or None,
        description=data.get("description") or None,
        color=color,
    )
    for segment in data.get("segments", []):
        embed.add_field(
            name=segment["name"],
            value=segment["value"],
            inline=bool(segment.get("inline", False)),
        )
    if record_id is not None:
        embed.set_footer(text=f"ID: {record_id}")
    return embed


def message_payload(data: dict, record_id: int | None = None, *, editing: bool = False) -> dict:
    """Build Discord arguments, clearing the previous format when editing."""
    if data.get("format", "embed") == "text":
        payload = {"content": render_text(data)}
        if editing:
            payload["embed"] = None
    else:
        payload = {"embed": _build_embed(data, record_id)}
        if editing:
            payload["content"] = None
    payload["allowed_mentions"] = discord.AllowedMentions.none()
    return payload


def _embed_data_from_message(message: discord.Message, stored: dict | None) -> dict:
    if isinstance(stored, dict) and ("title" in stored or "segments" in stored or "description" in stored):
        return {
            "format": stored.get("format", "embed"),
            "title": stored.get("title", ""),
            "description": stored.get("description", ""),
            "color": int(stored.get("color", EMBED_COLORS["Blau"])),
            "segments": list(stored.get("segments", [])),
        }
    if message.embeds:
        embed = message.embeds[0]
        color = embed.color.value if embed.color else EMBED_COLORS["Blau"]
        return {
            "title": embed.title or "",
            "description": embed.description or "",
            "color": color,
            "segments": [
                {"name": field.name, "value": field.value, "inline": field.inline}
                for field in embed.fields
            ],
        }
    return {"format": "text", "title": "", "description": message.content or "", "color": EMBED_COLORS["Blau"], "segments": []}


class HeaderModal(discord.ui.Modal):
    def __init__(self, editor: "EmbedMessageEditor"):
        super().__init__(title="Embed-Titel und Beschreibung")
        self.editor = editor
        self.title_input = discord.ui.TextInput(
            label="Titel", required=False, max_length=256,
            default=editor.data.get("title", ""), placeholder="Optionaler Embed-Titel",
        )
        self.description_input = discord.ui.TextInput(
            label="Beschreibung", style=discord.TextStyle.paragraph,
            required=False, max_length=4000,
            default=editor.data.get("description", ""), placeholder="Optionale Beschreibung",
        )
        self.add_item(self.title_input)
        self.add_item(self.description_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        self.editor.data["title"] = self.title_input.value.strip()
        self.editor.data["description"] = self.description_input.value.strip()
        await interaction.response.edit_message(content=None, embed=self.editor.preview_embed(), view=self.editor)


class SegmentModal(discord.ui.Modal):
    def __init__(self, editor: "EmbedMessageEditor", segment_type: str, index: int | None = None):
        super().__init__(title="Segment bearbeiten" if index is not None else "Segment hinzufügen")
        self.editor = editor
        self.segment_type = segment_type
        self.index = index
        current = editor.data["segments"][index] if index is not None else {}

        self.name_input = discord.ui.TextInput(
            label="Überschrift", required=True, max_length=256,
            default=current.get("name", ""), placeholder="Zum Beispiel: Basaltfarm",
        )
        self.add_item(self.name_input)

        if segment_type == "coordinates":
            self.x_input = discord.ui.TextInput(label="X", required=True, max_length=24, default=current.get("x", ""))
            self.y_input = discord.ui.TextInput(label="Y", required=True, max_length=24, default=current.get("y", ""))
            self.z_input = discord.ui.TextInput(label="Z", required=True, max_length=24, default=current.get("z", ""))
            self.dimension_input = discord.ui.TextInput(
                label="Dimension", required=True, max_length=64,
                default=current.get("dimension", "Overworld"),
            )
            for item in (self.x_input, self.y_input, self.z_input, self.dimension_input):
                self.add_item(item)
        elif segment_type == "progress":
            self.current_input = discord.ui.TextInput(
                label="Aktueller Fortschritt", required=True, max_length=16,
                default=str(current.get("current", "")), placeholder="Zum Beispiel: 32",
            )
            self.target_input = discord.ui.TextInput(
                label="Zielwert", required=True, max_length=16,
                default=str(current.get("target", "")), placeholder="Zum Beispiel: 64",
            )
            self.unit_input = discord.ui.TextInput(
                label="Einheit (optional)", required=False, max_length=32,
                default=current.get("unit", "Items"), placeholder="Items, Blöcke, Prozent …",
            )
            for item in (self.current_input, self.target_input, self.unit_input):
                self.add_item(item)
        else:
            self.value_input = discord.ui.TextInput(
                label="Materialien / Aufgaben" if segment_type == "checklist" else "Inhalt",
                style=discord.TextStyle.paragraph,
                required=True,
                max_length=1024,
                default=current.get("items_text", current.get("value", "")),
                placeholder="Ein Material oder eine Aufgabe pro Zeile" if segment_type == "checklist" else "Segmentinhalt",
            )
            self.add_item(self.value_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        if len(self.editor.data["segments"]) >= 25 and self.index is None:
            await interaction.response.send_message("❌ Ein Embed kann höchstens 25 Segmente enthalten.", ephemeral=True)
            return
        name = self.name_input.value.strip()
        if not name:
            await interaction.response.send_message("❌ Die Segmentüberschrift darf nicht leer sein.", ephemeral=True)
            return

        raw = {"type": self.segment_type, "name": name,
               "inline": self.editor.data["segments"][self.index].get("inline", False) if self.index is not None else False}
        if self.segment_type == "coordinates":
            raw.update(x=self.x_input.value, y=self.y_input.value, z=self.z_input.value,
                       dimension=self.dimension_input.value)
        elif self.segment_type == "progress":
            raw.update(current=self.current_input.value, target=self.target_input.value, unit=self.unit_input.value)
        elif self.segment_type == "checklist":
            raw["items_text"] = self.value_input.value
        else:
            raw["value"] = self.value_input.value
        try:
            segment = build_segment(raw)
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        if self.index is None:
            self.editor.data["segments"].append(segment)
        else:
            self.editor.data["segments"][self.index] = segment
        self.editor._refresh_segment_select()
        await interaction.response.edit_message(content=None, embed=self.editor.preview_embed(), view=self.editor)


class SegmentTypePicker(discord.ui.View):
    def __init__(self, editor: "EmbedMessageEditor"):
        super().__init__(timeout=300)
        self.editor = editor
        type_select = discord.ui.Select(
            placeholder="Segmenttyp auswählen",
            options=[
                discord.SelectOption(label="Freitext", value="text", description="Ein frei formulierter Abschnitt"),
                discord.SelectOption(label="Minecraft-Koordinaten", value="coordinates", description="X/Y/Z und Dimension"),
                discord.SelectOption(label="Fortschrittsbalken", value="progress", description="Aktueller Wert und Ziel"),
                discord.SelectOption(label="Material- / Aufgabenliste", value="checklist", description="Eine Zeile pro Material oder Aufgabe"),
            ],
        )
        type_select.callback = self._select_type
        self.add_item(type_select)

    async def _select_type(self, interaction: discord.Interaction) -> None:
        selected = interaction.data.get("values", [])
        if not selected:
            await interaction.response.defer()
            return
        await interaction.response.send_modal(SegmentModal(self.editor, selected[0]))

    @discord.ui.button(label="Zurück zum Embed", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(content=None, embed=self.editor.preview_embed(), view=self.editor)


class SegmentDeletePicker(discord.ui.View):
    def __init__(self, editor: "EmbedMessageEditor"):
        super().__init__(timeout=300)
        self.editor = editor
        segment_select = discord.ui.Select(
            placeholder="Segment zum Löschen auswählen",
            options=[
                discord.SelectOption(
                    label=segment["name"][:100],
                    description=segment["value"][:100] or None,
                    value=str(index),
                )
                for index, segment in enumerate(editor.data["segments"])
            ],
        )
        segment_select.callback = self._delete_segment
        self.add_item(segment_select)

    async def _delete_segment(self, interaction: discord.Interaction) -> None:
        selected = interaction.data.get("values", [])
        if not selected:
            await interaction.response.defer()
            return
        index = int(selected[0])
        self.editor.data["segments"].pop(index)
        self.editor._refresh_segment_select()
        await interaction.response.edit_message(
            content=None,
            embed=self.editor.preview_embed(),
            view=self.editor,
        )

    @discord.ui.button(label="Abbrechen", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.edit_message(
            content=None, embed=self.editor.preview_embed(), view=self.editor,
        )


class EmbedMessageEditor(discord.ui.View):
    def __init__(
        self,
        bot: commands.Bot,
        guild_id: int,
        data: dict | None = None,
        record_id: int | None = None,
        channel_id: int | None = None,
    ):
        super().__init__(timeout=900)
        self.bot = bot
        self.guild_id = guild_id
        self.data = data or {"format": "embed", "title": "", "description": "", "color": EMBED_COLORS["Blau"], "segments": []}
        self.record_id = record_id
        self.channel_id = channel_id

        channel_select = discord.ui.ChannelSelect(
            placeholder="Zielkanal für das Embed auswählen",
            min_values=1,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0,
        )
        channel_select.callback = self._select_channel
        self.add_item(channel_select)

        self.color_select: discord.ui.Select | None = None
        self._refresh_color_select()
        self.segment_select: discord.ui.Select | None = None
        self._refresh_segment_select()

    def _refresh_color_select(self) -> None:
        if self.color_select is not None:
            self.remove_item(self.color_select)
        self.color_select = discord.ui.Select(
            placeholder="Embed-Farbe auswählen",
            options=[
                discord.SelectOption(label=name, value=str(value), default=value == self.data["color"])
                for name, value in EMBED_COLORS.items()
            ],
            row=2,
        )
        self.color_select.callback = self._select_color
        self.add_item(self.color_select)

    def _refresh_segment_select(self) -> None:
        if self.segment_select is not None:
            self.remove_item(self.segment_select)
            self.segment_select = None
        if self.data["segments"]:
            self.segment_select = discord.ui.Select(
                placeholder="Segment zum Bearbeiten auswählen",
                options=[
                    discord.SelectOption(
                        label=segment["name"][:100],
                        description=segment["value"][:100] or None,
                        value=str(index),
                    )
                    for index, segment in enumerate(self.data["segments"])
                ],
                row=3,
            )
            self.segment_select.callback = self._edit_segment
            self.add_item(self.segment_select)

    def preview_embed(self) -> discord.Embed:
        embed = _build_embed(self.data)
        if not (self.data.get("title") or self.data.get("description") or self.data["segments"]):
            embed.description = "Nutze die Buttons, um Titel, Beschreibung oder Segmente hinzuzufügen."
        destination = f"<#{self.channel_id}>" if self.channel_id else "Noch kein Kanal ausgewählt"
        mode = f"ID `{self.record_id}` bearbeiten" if self.record_id is not None else "Neue Nachricht"
        footer = f"{mode} · Ziel: {destination} · Segmente: {len(self.data['segments'])}/25"
        if self.record_id is not None:
            footer += f" · ID: {self.record_id}"
        total_chars = len(self.data.get("title", "")) + len(self.data.get("description", ""))
        total_chars += sum(len(segment["name"]) + len(segment["value"]) for segment in self.data["segments"])
        footer += " | Format: " + ("Text" if self.data.get("format") == "text" else "Embed")
        if total_chars + len(footer) <= 6000:
            embed.set_footer(text=footer)
        return embed

    async def _select_channel(self, interaction: discord.Interaction) -> None:
        selected = interaction.data.get("values", [])
        self.channel_id = int(selected[0]) if selected else None
        await interaction.response.edit_message(embed=self.preview_embed(), view=self)

    async def _select_color(self, interaction: discord.Interaction) -> None:
        selected = interaction.data.get("values", [])
        if selected:
            self.data["color"] = int(selected[0])
            self._refresh_color_select()
        await interaction.response.edit_message(embed=self.preview_embed(), view=self)

    @discord.ui.button(label="Format wechseln", style=discord.ButtonStyle.secondary, row=4)
    async def toggle_format(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        self.data["format"] = "text" if self.data.get("format", "embed") == "embed" else "embed"
        await interaction.response.edit_message(embed=self.preview_embed(), view=self)

    async def _edit_segment(self, interaction: discord.Interaction) -> None:
        selected = interaction.data.get("values", [])
        if not selected:
            await interaction.response.defer()
            return
        index = int(selected[0])
        segment_type = self.data["segments"][index].get("type", "text")
        await interaction.response.send_modal(SegmentModal(self, segment_type, index))

    @discord.ui.button(label="Titel / Beschreibung", style=discord.ButtonStyle.secondary, row=1)
    async def edit_header(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        await interaction.response.send_modal(HeaderModal(self))

    @discord.ui.button(label="Segment hinzufügen", style=discord.ButtonStyle.primary, row=1)
    async def add_segment(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if len(self.data["segments"]) >= 25:
            await interaction.response.send_message("❌ Ein Embed kann höchstens 25 Segmente enthalten.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content="Wähle den Segmenttyp aus:",
            embed=None,
            view=SegmentTypePicker(self),
        )

    @discord.ui.button(label="Segment löschen", style=discord.ButtonStyle.danger, row=1)
    async def remove_segment(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not self.data["segments"]:
            await interaction.response.send_message("ℹ️ Es gibt keine Segmente zum Löschen.", ephemeral=True)
            return
        await interaction.response.edit_message(
            content="Wähle das Segment aus, das gelöscht werden soll:",
            embed=None,
            view=SegmentDeletePicker(self),
        )

    @discord.ui.button(label="Speichern", style=discord.ButtonStyle.success, row=4)
    async def save(self, interaction: discord.Interaction, button: discord.ui.Button) -> None:
        if not interaction.guild or interaction.guild_id != self.guild_id:
            await interaction.response.send_message("❌ Diese Nachricht gehört zu einem anderen Server.", ephemeral=True)
            return
        permission = "discord.nachricht.bearbeiten" if self.record_id is not None else "discord.nachricht.neu"
        if not _can_manage_named_messages(interaction, permission):
            await interaction.response.send_message("❌ Nur Mods, Devs und Admins dürfen das.", ephemeral=True)
            return
        if not self.channel_id:
            await interaction.response.send_message("❌ Wähle zuerst einen Zielkanal aus.", ephemeral=True)
            return
        if not (self.data.get("title") or self.data.get("description") or self.data.get("segments")):
            await interaction.response.send_message("❌ Füge einen Titel, eine Beschreibung oder ein Segment hinzu.", ephemeral=True)
            return
        total_chars = len(self.data.get("title", "")) + len(self.data.get("description", ""))
        total_chars += sum(len(segment["name"]) + len(segment["value"]) for segment in self.data["segments"])
        if self.data.get("format") == "text" and len(render_text(self.data)) > 2000:
            await interaction.response.send_message("Textnachrichten duerfen maximal 2.000 Zeichen enthalten.", ephemeral=True)
            return
        if self.data.get("format") != "text" and total_chars > 6000:
            await interaction.response.send_message(
                "❌ Der gesamte Embed-Inhalt darf höchstens 6.000 Zeichen haben.", ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        guild = interaction.guild
        channel = guild.get_channel(self.channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(self.channel_id)
            except discord.HTTPException:
                channel = None
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await interaction.followup.send("❌ Der ausgewählte Textkanal ist nicht erreichbar.", ephemeral=True)
            return

        supabase = get_service_supabase()
        now = datetime.now(timezone.utc).isoformat()
        try:
            if self.record_id is None:
                message = await channel.send(**message_payload(self.data))
                record_id = None
                try:
                    result = supabase.table("editable_messages").insert({
                        "guild_id": str(self.guild_id),
                        "channel_id": str(channel.id),
                        "message_id": str(message.id),
                        "embed_data": self.data,
                        "created_by": str(interaction.user.id),
                        "updated_by": str(interaction.user.id),
                    }).execute()
                    record_id = result.data[0]["id"]
                    if self.data.get("format", "embed") == "embed":
                        await message.edit(**message_payload(self.data, record_id, editing=True))
                except Exception:
                    if record_id is not None:
                        try:
                            supabase.table("editable_messages").delete().eq("guild_id", str(self.guild_id)).eq("id", record_id).execute()
                        except Exception:
                            logger.exception("Could not clean up new embed record %s", record_id)
                    await message.delete()
                    raise
                await interaction.followup.send(
                    f"✅ Embed erstellt. **ID:** `{record_id}`\n"
                    f"Zum Bearbeiten: `/nachricht bearbeiten id:{record_id}`",
                    ephemeral=True,
                )
                self.stop()
                return

            record = _get_message_record(self.guild_id, self.record_id)
            if not record:
                await interaction.followup.send("❌ Diese Nachrichten-ID wurde nicht gefunden.", ephemeral=True)
                return
            old_channel = self.bot.get_channel(int(record["channel_id"]))
            if old_channel is None:
                old_channel = await self.bot.fetch_channel(int(record["channel_id"]))
            old_message = await old_channel.fetch_message(int(record["message_id"]))
            if not self.bot.user or old_message.author.id != self.bot.user.id:
                await interaction.followup.send("❌ Die gespeicherte Nachricht gehört nicht mehr dem Bot.", ephemeral=True)
                return

            if channel.id == old_channel.id:
                message = await old_message.edit(**message_payload(self.data, self.record_id, editing=True))
            else:
                message = await channel.send(**message_payload(self.data, self.record_id))
            try:
                supabase.table("editable_messages").update({
                    "channel_id": str(channel.id),
                    "message_id": str(message.id),
                    "embed_data": self.data,
                    "updated_by": str(interaction.user.id),
                    "updated_at": now,
                }).eq("guild_id", str(self.guild_id)).eq("id", self.record_id).execute()
            except Exception:
                if channel.id != old_channel.id:
                    await message.delete()
                raise
            if channel.id != old_channel.id:
                try:
                    await old_message.delete()
                except discord.HTTPException:
                    logger.warning("Could not remove old embed message for record %s", self.record_id)
            await interaction.followup.send(
                f"✅ Embed mit ID `{self.record_id}` aktualisiert.", ephemeral=True,
            )
            self.stop()
        except discord.Forbidden:
            await interaction.followup.send("❌ Dem Bot fehlen Rechte im ausgewählten Kanal.", ephemeral=True)
        except discord.NotFound:
            await interaction.followup.send("❌ Die gespeicherte Nachricht wurde gelöscht.", ephemeral=True)
        except Exception:
            logger.exception("Saving embed message record %s failed", self.record_id)
            await interaction.followup.send("❌ Das Embed konnte nicht gespeichert werden.", ephemeral=True)


class EditableMessagesCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    message_group = app_commands.Group(
        name="nachricht",
        description="Erstelle und bearbeite Bot-Embeds",
    )

    @message_group.command(name="liste", description="Liste bearbeitbare Nachrichten mit IDs und Modulen auf")
    @app_commands.describe(seite="Seite der Nachrichtenliste")
    async def list_messages(
        self, interaction: discord.Interaction, seite: app_commands.Range[int, 1, 100000] = 1,
    ) -> None:
        if not interaction.guild:
            await interaction.response.send_message("Der Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        if not _can_manage_named_messages(interaction):
            await interaction.response.send_message("Nur Mods, Devs und Admins dürfen das.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True)
        page_size = 4
        start = (seite - 1) * page_size

        def load_page():
            return (get_service_supabase().table("editable_messages")
                    .select("id,channel_id,message_id,embed_data")
                    .eq("guild_id", str(interaction.guild_id))
                    .order("id").range(start, start + page_size).execute().data or [])

        try:
            rows = await asyncio.to_thread(load_page)
            if not rows:
                await interaction.followup.send("Keine bearbeitbaren Nachrichten auf dieser Seite.", ephemeral=True)
                return
            embed = discord.Embed(title="Bearbeitbare Nachrichten", color=discord.Color.blurple())
            for row in rows[:page_size]:
                data = row.get("embed_data") or {}
                title = str(data.get("title") or "Ohne Titel")[:80]
                segments = data.get("segments") or []
                names = [str(segment.get("name") or "Ohne Namen")[:28]
                         for segment in segments if isinstance(segment, dict)]
                modules = ", ".join(names) or "Keine"
                channel_id, message_id = str(row["channel_id"]), str(row["message_id"])
                link = f"https://discord.com/channels/{interaction.guild_id}/{channel_id}/{message_id}"
                embed.add_field(
                    name=f"ID {row['id']} · {title}"[:256],
                    value=f"[Nachricht öffnen]({link}) · <#{channel_id}>\nModule: {modules}",
                    inline=False,
                )
            hint = f"Seite {seite} · Bearbeiten mit /nachricht bearbeiten"
            if len(rows) > page_size:
                hint += f" · Weiter mit /nachricht liste seite:{seite + 1}"
            embed.set_footer(text=hint)
            await interaction.followup.send(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            logger.exception("Listing editable messages failed for guild %s", interaction.guild_id)
            await interaction.followup.send("Die Nachrichtenliste konnte nicht geladen werden.", ephemeral=True)

    @message_group.command(name="neu", description="Erstelle ein später bearbeitbares Embed")
    async def create_message(self, interaction: discord.Interaction) -> None:
        if not interaction.guild:
            await interaction.response.send_message("❌ Der Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        if not _can_manage_named_messages(interaction):
            await interaction.response.send_message("❌ Nur Mods, Devs und Admins dürfen das.", ephemeral=True)
            return
        editor = EmbedMessageEditor(self.bot, interaction.guild_id)
        await interaction.response.send_message(
            embed=editor.preview_embed(), view=editor, ephemeral=True,
        )

    @message_group.command(name="bearbeiten", description="Bearbeite ein Embed über seine ID")
    @app_commands.describe(id="ID, die beim Erstellen des Embeds ausgegeben wurde")
    async def edit_message(
        self,
        interaction: discord.Interaction,
        id: app_commands.Range[int, 1, 9_007_199_254_740_991],
    ) -> None:
        if not interaction.guild:
            await interaction.response.send_message("❌ Der Befehl funktioniert nur auf einem Server.", ephemeral=True)
            return
        if not _can_manage_named_messages(interaction):
            await interaction.response.send_message("❌ Nur Mods, Devs und Admins dürfen das.", ephemeral=True)
            return
        try:
            record = _get_message_record(interaction.guild_id, id)
            if not record:
                await interaction.response.send_message("❌ Diese Nachrichten-ID wurde nicht gefunden.", ephemeral=True)
                return
            channel = self.bot.get_channel(int(record["channel_id"]))
            if channel is None:
                channel = await self.bot.fetch_channel(int(record["channel_id"]))
            if not isinstance(channel, (discord.TextChannel, discord.Thread)):
                await interaction.response.send_message("❌ Der gespeicherte Nachrichtenkanal ist nicht erreichbar.", ephemeral=True)
                return
            message = await channel.fetch_message(int(record["message_id"]))
            if not self.bot.user or message.author.id != self.bot.user.id:
                await interaction.response.send_message("❌ Die gespeicherte Nachricht gehört nicht mehr dem Bot.", ephemeral=True)
                return
            data = _embed_data_from_message(message, record.get("embed_data"))
            editor = EmbedMessageEditor(
                self.bot,
                interaction.guild_id,
                data=data,
                record_id=id,
                channel_id=channel.id,
            )
            await interaction.response.send_message(
                embed=editor.preview_embed(), view=editor, ephemeral=True,
            )
        except discord.NotFound:
            await interaction.response.send_message("❌ Die gespeicherte Nachricht wurde gelöscht.", ephemeral=True)
        except discord.Forbidden:
            await interaction.response.send_message("❌ Dem Bot fehlen Rechte, um die Nachricht zu lesen.", ephemeral=True)
        except Exception:
            logger.exception("Opening editor for embed message %s failed", id)
            await interaction.response.send_message("❌ Der Embed-Editor konnte nicht geöffnet werden.", ephemeral=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(EditableMessagesCog(bot))
