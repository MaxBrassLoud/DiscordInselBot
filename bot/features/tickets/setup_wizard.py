"""
bot/features/tickets/setup_wizard.py
=====================================
Schritt-für-Schritt Setup-Wizard für das Ticket-System via Discord.
Ersetzt den alten TicketSetupView in setup_views.py durch eine
geführte, klar strukturierte Erfahrung.

FLOW:
  /ticket setup
    → Step 1: Panel-Kanal wählen
    → Step 2: Standard-Kategorie wählen
    → Step 3: Log-Kanal & Ping-Kanal (optional)
    → Step 4: Module hinzufügen (wiederholbar)
    → Step 5: Bestätigung & Panel senden

  Fortschritt wird in der Embed angezeigt.
  Jeder Schritt ist einzeln lösbar/überspringbar.
"""

from __future__ import annotations

import discord
from bot.features.setup_ui import add_dashboard_button, wizard_embed
from bot.core.supabase_client import get_supabase
from bot.utils.logger import get_logger

logger = get_logger("tickets.wizard")

MAX_MODULES = 10



# ══════════════════════════════════════════════════════════════════════════════
# STEP 1 – Panel-Kanal
# ══════════════════════════════════════════════════════════════════════════════

class WizardStep1View(discord.ui.View):
    """Schritt 1: Panel-Kanal auswählen."""

    def __init__(self, guild_id: int, bot: discord.Client, state: dict):
        super().__init__(timeout=300)
        self.guild_id = str(guild_id)
        self.bot      = bot
        self.state    = state  # shared state dict

        sel = discord.ui.ChannelSelect(
            placeholder="📢 Panel-Kanal auswählen (Pflicht)…",
            min_values=1, max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0,
        )
        sel.callback = self._on_channel
        self.add_item(sel)

        add_dashboard_button(self, "tickets", self.guild_id, row=1)

    def build_embed(self) -> discord.Embed:
        current = self.state.get("panel_channel_id")
        return wizard_embed("Tickets", total=5,
            step=1,
            title="Panel-Kanal wählen",
            description=(
                "Wähle den Kanal in dem der **Ticket-Erstellungs-Button** erscheinen soll.\n\n"
                "Mitglieder drücken dort auf den Button um ein Ticket zu öffnen.\n"
                "Empfehlung: Ein `#support` oder `#hilfe` Kanal."
            ),
            fields=[
                ("Aktuell",
                 f"<#{current}>" if current else "*Noch nicht gesetzt*",
                 True),
            ],
        )

    async def _on_channel(self, interaction: discord.Interaction):
        self.state["panel_channel_id"] = interaction.data["values"][0]
        view = WizardStep2View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 2 – Kategorie
# ══════════════════════════════════════════════════════════════════════════════

class WizardStep2View(discord.ui.View):
    def __init__(self, guild_id: int, bot: discord.Client, state: dict):
        super().__init__(timeout=300)
        self.guild_id = str(guild_id)
        self.bot      = bot
        self.state    = state

        sel = discord.ui.ChannelSelect(
            placeholder="📁 Standard-Kategorie für neue Ticket-Kanäle (Pflicht)…",
            min_values=1, max_values=1,
            channel_types=[discord.ChannelType.category],
            row=0,
        )
        sel.callback = self._on_cat
        self.add_item(sel)

        back = discord.ui.Button(label="← Zurück", style=discord.ButtonStyle.secondary, row=1)
        back.callback = self._on_back
        self.add_item(back)

    def build_embed(self) -> discord.Embed:
        current = self.state.get("category_id")
        return wizard_embed("Tickets", total=5,
            step=2,
            title="Kategorie wählen",
            description=(
                "Wähle die **Kategorie** in der neue Ticket-Kanäle erstellt werden.\n\n"
                "Tipp: Erstelle eine separate Kategorie `🎫 Tickets` dafür.\n"
                "Einzelne Module können später eigene Kategorien bekommen."
            ),
            fields=[
                ("Aktuell", f"<#{current}>" if current else "*Noch nicht gesetzt*", True),
                ("Panel-Kanal", f"<#{self.state.get('panel_channel_id', '?')}>", True),
            ],
        )

    async def _on_cat(self, interaction: discord.Interaction):
        self.state["category_id"] = interaction.data["values"][0]
        view = WizardStep3View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    async def _on_back(self, interaction: discord.Interaction):
        view = WizardStep1View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 3 – Log- & Ping-Kanäle (optional)
# ══════════════════════════════════════════════════════════════════════════════

class WizardStep3View(discord.ui.View):
    def __init__(self, guild_id: int, bot: discord.Client, state: dict):
        super().__init__(timeout=300)
        self.guild_id = str(guild_id)
        self.bot      = bot
        self.state    = state
        self._rebuild()

    def _rebuild(self):
        self.clear_items()

        log_sel = discord.ui.ChannelSelect(
            placeholder="📋 Log-Kanal (optional) – Ticket-Protokolle",
            min_values=0, max_values=1,
            channel_types=[discord.ChannelType.text],
            row=0,
        )
        log_sel.callback = self._on_log
        self.add_item(log_sel)

        ping_sel = discord.ui.ChannelSelect(
            placeholder="🔔 Staff-Ping Kanal (optional) – Neue Ticket Benachrichtigungen",
            min_values=0, max_values=1,
            channel_types=[discord.ChannelType.text],
            row=1,
        )
        ping_sel.callback = self._on_ping
        self.add_item(ping_sel)

        next_btn = discord.ui.Button(
            label="Weiter → Module hinzufügen",
            style=discord.ButtonStyle.success,
            row=2,
        )
        next_btn.callback = self._on_next
        self.add_item(next_btn)

        back = discord.ui.Button(label="← Zurück", style=discord.ButtonStyle.secondary, row=2)
        back.callback = self._on_back
        self.add_item(back)

    def build_embed(self) -> discord.Embed:
        log_id  = self.state.get("log_channel_id")
        ping_id = self.state.get("staff_ping_channel_id")
        return wizard_embed("Tickets", total=5,
            step=3,
            title="Log- & Benachrichtigungs-Kanäle (optional)",
            description=(
                "Diese Kanäle sind **optional** aber empfohlen:\n\n"
                "**📋 Log-Kanal:** Hier erscheinen Links zu allen neuen und geschlossenen Tickets.\n"
                "**🔔 Staff-Ping:** Hier werden Staff-Rollen bei neuen Tickets gepingt.\n\n"
                "Klicke *Weiter* um diesen Schritt zu überspringen."
            ),
            fields=[
                ("📋 Log-Kanal",  f"<#{log_id}>" if log_id else "*nicht gesetzt*",  True),
                ("🔔 Staff-Ping", f"<#{ping_id}>" if ping_id else "*nicht gesetzt*", True),
            ],
        )

    async def _on_log(self, interaction: discord.Interaction):
        vals = interaction.data.get("values", [])
        self.state["log_channel_id"] = vals[0] if vals else None
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_ping(self, interaction: discord.Interaction):
        vals = interaction.data.get("values", [])
        self.state["staff_ping_channel_id"] = vals[0] if vals else None
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_next(self, interaction: discord.Interaction):
        view = WizardStep4View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    async def _on_back(self, interaction: discord.Interaction):
        view = WizardStep2View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 4 – Module hinzufügen
# ══════════════════════════════════════════════════════════════════════════════

class WizardStep4View(discord.ui.View):
    def __init__(self, guild_id: int, bot: discord.Client, state: dict):
        super().__init__(timeout=300)
        self.guild_id             = str(guild_id)
        self.bot                  = bot
        self.state                = state
        self._rebuild()

    def _rebuild(self):
        self.clear_items()
        mods = self.state.get("modules", [])

        if len(mods) < MAX_MODULES:
            add_btn = discord.ui.Button(
                label=f"➕ Modul hinzufügen ({len(mods)}/{MAX_MODULES})",
                style=discord.ButtonStyle.primary,
                row=0,
            )
            add_btn.callback = self._on_add
            self.add_item(add_btn)

        if mods:
            remove_btn = discord.ui.Button(
                label=f"🗑️ Letztes Modul entfernen",
                style=discord.ButtonStyle.secondary,
                row=0,
            )
            remove_btn.callback = self._on_remove
            self.add_item(remove_btn)

            next_btn = discord.ui.Button(
                label="Weiter → Abschließen",
                style=discord.ButtonStyle.success,
                row=1,
            )
            next_btn.callback = self._on_next
            self.add_item(next_btn)

        back = discord.ui.Button(label="← Zurück", style=discord.ButtonStyle.secondary, row=1)
        back.callback = self._on_back
        self.add_item(back)

    def build_embed(self) -> discord.Embed:
        mods = self.state.get("modules", [])
        mod_text = "\n".join(
            f"{m.get('button_emoji','🎫')} **{m['name']}** – {m.get('description','')[:50]}"
            for m in mods
        ) if mods else "*Noch keine Module*"

        return wizard_embed("Tickets", total=5,
            step=4,
            title="Ticket-Module hinzufügen",
            description=(
                "Füge die **Kategorien** hinzu für die Tickets erstellt werden können.\n\n"
                "Beispiele: `🔧 Support`, `💰 Kauf/Verkauf`, `📋 Bewerbung`\n\n"
                "Mitglieder wählen nach dem Öffnen des Panels ein Modul. Füge mindestens ein Modul hinzu."
            ),
            fields=[
                (f"Module ({len(mods)}/{MAX_MODULES})", mod_text, False),
            ],
        )

    async def _on_add(self, interaction: discord.Interaction):
        modal = WizardModuleModal(self)
        await interaction.response.send_modal(modal)

    async def _on_remove(self, interaction: discord.Interaction):
        mods = self.state.get("modules", [])
        if mods:
            mods.pop()
            self.state["modules"] = mods
        self._rebuild()
        await interaction.response.edit_message(embed=self.build_embed(), view=self)

    async def _on_next(self, interaction: discord.Interaction):
        view = WizardStep5View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)

    async def _on_back(self, interaction: discord.Interaction):
        view = WizardStep3View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


class WizardModuleModal(discord.ui.Modal, title="Ticket-Modul hinzufügen"):
    mod_name     = discord.ui.TextInput(label="Modul-Name", placeholder="z.B. Support", required=True, max_length=50)
    mod_desc     = discord.ui.TextInput(label="Kurze Beschreibung", placeholder="z.B. Hilfe bei Problemen", required=True, max_length=200)
    mod_question = discord.ui.TextInput(
        label="Frage beim Öffnen eines Tickets",
        style=discord.TextStyle.paragraph,
        placeholder="z.B. Beschreibe dein Anliegen so detailliert wie möglich.",
        required=True, max_length=300,
    )
    mod_emoji    = discord.ui.TextInput(
        label="Button-Emoji (optional)", placeholder="🎫", required=False, max_length=100
    )
    mod_max      = discord.ui.TextInput(
        label="Offene Tickets pro Mitglied (1–99)", placeholder="1", required=True, max_length=2, default="1"
    )

    def __init__(self, parent_view: WizardStep4View):
        super().__init__()
        self.parent = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        try:
            max_t = int(self.mod_max.value)
            if not 1 <= max_t <= 99:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("Gib eine Anzahl von 1 bis 99 ein. Öffne das Modulformular erneut.", ephemeral=True)
            return

        raw_emoji = self.mod_emoji.value.strip() or "🎫"

        mod_data = {
            "name":           self.mod_name.value,
            "description":    self.mod_desc.value,
            "modal_question": self.mod_question.value,
            "button_emoji":   raw_emoji,
            "max_tickets":    max_t,
            "staff_role_ids": [],
            "category_id":    None,
        }
        view = WizardModuleRolePicker(mod_data=mod_data, parent_view=self.parent)
        await interaction.response.edit_message(embed=_module_role_embed(mod_data), view=view)


def _module_role_embed(mod_data: dict) -> discord.Embed:
    emoji = mod_data.get("button_emoji", "🎫")
    if str(emoji).startswith("<"):
        emoji = "🎫"
    roles = ", ".join(f"<@&{r}>" for r in mod_data.get("staff_role_ids", [])) or "*noch nicht gewählt*"
    cat   = f"<#{mod_data['category_id']}>" if mod_data.get("category_id") else "*globale Standard-Kategorie*"
    embed = discord.Embed(
        title=f"{emoji} Modul: {mod_data['name']}",
        description=(
            f"**Beschreibung:** {mod_data['description']}\n"
            f"**Max. Tickets:** {mod_data['max_tickets']}/User\n\n"
            "Wähle nun die **Staff-Rollen** die Zugriff auf dieses Modul haben.\n"
            "Optional: Wähle eine eigene Kategorie für die Ticket-Kanäle dieses Moduls."
        ),
        color=discord.Color.blurple(),
    )
    embed.add_field(name="👮 Staff-Rollen",  value=roles, inline=True)
    embed.add_field(name="📁 Kategorie",     value=cat,   inline=True)
    return embed


class WizardModuleRolePicker(discord.ui.View):
    def __init__(self, mod_data: dict, parent_view: WizardStep4View):
        super().__init__(timeout=180)
        self.mod_data    = mod_data
        self.parent_view = parent_view

        role_sel = discord.ui.RoleSelect(
            placeholder="👮 Staff-Rollen für dieses Modul (Pflicht)…",
            min_values=1, max_values=10,
            row=0,
        )
        role_sel.callback = self._on_roles
        self.add_item(role_sel)

        cat_sel = discord.ui.ChannelSelect(
            placeholder="📁 Eigene Kategorie (optional – leer = globale Standard)",
            min_values=0, max_values=1,
            channel_types=[discord.ChannelType.category],
            row=1,
        )
        cat_sel.callback = self._on_cat
        self.add_item(cat_sel)

        self._confirm = discord.ui.Button(
            label="Modul übernehmen",
            style=discord.ButtonStyle.success,
            disabled=True,
            row=2,
        )
        self._confirm.callback = self._on_confirm
        self.add_item(self._confirm)

    async def _on_roles(self, interaction: discord.Interaction):
        self.mod_data["staff_role_ids"] = interaction.data["values"]
        self._confirm.disabled = False
        await interaction.response.edit_message(embed=_module_role_embed(self.mod_data), view=self)

    async def _on_cat(self, interaction: discord.Interaction):
        vals = interaction.data.get("values", [])
        self.mod_data["category_id"] = vals[0] if vals else None
        await interaction.response.edit_message(embed=_module_role_embed(self.mod_data), view=self)

    async def _on_confirm(self, interaction: discord.Interaction):
        self.parent_view.state["modules"].append(self.mod_data)
        self.parent_view._rebuild()
        await interaction.response.edit_message(embed=self.parent_view.build_embed(), view=self.parent_view)

    @discord.ui.button(label="Modul verwerfen", style=discord.ButtonStyle.secondary, row=2)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(embed=self.parent_view.build_embed(), view=self.parent_view)


# ══════════════════════════════════════════════════════════════════════════════
# STEP 5 – Abschließen & Panel senden
# ══════════════════════════════════════════════════════════════════════════════

class WizardStep5View(discord.ui.View):
    def __init__(self, guild_id: int, bot: discord.Client, state: dict):
        super().__init__(timeout=300)
        self.guild_id             = str(guild_id)
        self.bot                  = bot
        self.state                = state
        self._rebuild()

    def _rebuild(self):
        self.clear_items()

        finish_btn = discord.ui.Button(
            label="🚀 Setup abschließen & Panel senden",
            style=discord.ButtonStyle.success,
            row=0,
        )
        finish_btn.callback = self._on_finish
        self.add_item(finish_btn)

        add_dashboard_button(self, "tickets", self.guild_id, row=0)

        back = discord.ui.Button(label="← Zurück", style=discord.ButtonStyle.secondary, row=1)
        back.callback = self._on_back
        self.add_item(back)

    def build_embed(self) -> discord.Embed:
        mods = self.state.get("modules", [])
        mod_text = "\n".join(
            f"{m.get('button_emoji','🎫')} **{m['name']}** ({len(m.get('staff_role_ids',[]))} Staff-Rollen)"
            for m in mods
        )
        return wizard_embed("Tickets", total=5,
            step=5,
            title="Alles bereit – Setup abschließen",
            description=(
                "Überprüfe deine Konfiguration und klicke auf **Setup abschließen** um das Panel zu senden.\n\n"
                "Das Ticket-Panel wird in deinen konfigurierten Panel-Kanal gesendet.\n"
                "Du kannst das Setup jederzeit über `/ticket bearbeiten` oder das Web-Dashboard anpassen."
            ),
            fields=[
                ("📢 Panel-Kanal",    f"<#{self.state.get('panel_channel_id','?')}>",                True),
                ("📁 Kategorie",      f"<#{self.state.get('category_id','?')}>",                     True),
                ("📋 Log-Kanal",      f"<#{self.state.get('log_channel_id')}>" if self.state.get("log_channel_id") else "*–*",  True),
                ("🔔 Staff-Ping",     f"<#{self.state.get('staff_ping_channel_id')}>" if self.state.get("staff_ping_channel_id") else "*–*", True),
                (f"📂 Module ({len(mods)})", mod_text or "*keine*",                                  False),
            ],
            color=discord.Color.green(),
        )

    async def _on_finish(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            from .panel_view import TicketPanelView, build_ticket_panel_embed

            supabase  = get_supabase()
            guild     = interaction.guild
            guild_id  = str(guild.id)
            state     = self.state

            # ── Save server config ────────────────────────────────────────────
            await _save_server_config(guild_id, state)

            # ── Save modules ──────────────────────────────────────────────────
            for mod in state["modules"]:
                if not mod.get("id"):
                    values = {key: mod[key] for key in ("name", "description", "max_tickets", "modal_question", "button_emoji")}
                    values.update(server_id=guild_id, category_id=mod.get("category_id") or state["category_id"])
                    result = supabase.table("ticket_modules").insert(values).execute()
                    mod["id"] = result.data[0]["id"]
                existing = supabase.table("ticket_module_roles").select("role_id").eq("module_id", mod["id"]).execute()
                assigned = {str(row["role_id"]) for row in existing.data}
                missing = [{"module_id": mod["id"], "role_id": role} for role in mod["staff_role_ids"] if role not in assigned]
                if missing:
                    supabase.table("ticket_module_roles").insert(missing).execute()

            db_modules = supabase.table("ticket_modules").select("*").eq("server_id", guild_id).execute().data
            # ── Send panel ────────────────────────────────────────────────────
            panel_channel = guild.get_channel(int(state["panel_channel_id"]))
            if not panel_channel:
                await interaction.followup.send("❌ Panel-Kanal nicht gefunden!", ephemeral=True)
                return

            # Persistente View mit statischer custom_id – kein Neustart nötig
            embed      = build_ticket_panel_embed(db_modules)
            panel_view = TicketPanelView(bot=self.bot)
            panel_msg  = await panel_channel.send(embed=embed, view=panel_view)

            supabase.table("ticket_servers").update({
                "panel_message_id": str(panel_msg.id),
            }).eq("server_id", guild_id).execute()

            # ── Success ───────────────────────────────────────────────────────
            success_embed = discord.Embed(
                title="🎉 Ticket-System eingerichtet!",
                description=(
                    f"✅ Panel in <#{state['panel_channel_id']}> gesendet!\n\n"
                    f"**{len(db_modules)} Module** wurden konfiguriert.\n\n"
                    f"Mitglieder können jetzt Tickets erstellen.\n\n"
                    "Änderungen sind über `/ticket bearbeiten` möglich."
                ),
                color=discord.Color.green(),
            )
            success_embed.set_footer(text="Ticket-System by Insel Bot")
            for item in self.children:
                item.disabled = True
            await interaction.edit_original_response(embed=success_embed, view=None)

        except Exception as e:
            logger.error(f"[WizardStep5] {e}")
            await interaction.followup.send(f"❌ Fehler: {e}", ephemeral=True)


    async def _on_back(self, interaction: discord.Interaction):
        view = WizardStep4View(self.guild_id, self.bot, self.state)
        await interaction.response.edit_message(embed=view.build_embed(), view=view)


# ══════════════════════════════════════════════════════════════════════════════
# SHARED: save server config
# ══════════════════════════════════════════════════════════════════════════════

async def _save_server_config(guild_id: str, state: dict):
    supabase = get_supabase()
    data = {
        "server_id":             guild_id,
        "category_id":           state.get("category_id"),
        "panel_channel_id":      state.get("panel_channel_id"),
        "log_channel_id":        state.get("log_channel_id"),
        "staff_ping_channel_id": state.get("staff_ping_channel_id"),
    }
    existing = supabase.table("ticket_servers").select("server_id").eq("server_id", guild_id).execute()
    if existing.data:
        supabase.table("ticket_servers").update(data).eq("server_id", guild_id).execute()
    else:
        data["ticket_counter"] = 0
        supabase.table("ticket_servers").insert(data).execute()


# ══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT: create initial wizard
# ══════════════════════════════════════════════════════════════════════════════

async def start_ticket_wizard(
    interaction: discord.Interaction,
    bot: discord.Client,
    existing_config: dict | None = None,
) -> None:
    """
    Startet den Ticket-Setup-Wizard.
    Wenn existing_config vorhanden, wird von den aktuellen Werten vorausgefüllt.
    """
    state: dict = {
        "panel_channel_id":      None,
        "category_id":           None,
        "log_channel_id":        None,
        "staff_ping_channel_id": None,
        "modules":               [],
    }

    # Pre-fill from existing config
    if existing_config:
        for key in ["panel_channel_id", "category_id", "log_channel_id", "staff_ping_channel_id"]:
            if existing_config.get(key):
                state[key] = existing_config[key]

    view = WizardStep1View(
        guild_id=interaction.guild_id,
        bot=bot,
        state=state,
    )

    await interaction.response.send_message(
        embed=view.build_embed(),
        view=view,
        ephemeral=True,
    )