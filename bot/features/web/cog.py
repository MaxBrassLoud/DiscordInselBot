"""bot/features/web/cog.py – /web_setup Command"""

import discord
import os
from discord.ext import commands
from discord import app_commands

from bot.core.setup_catalog import SETUP_GROUPS
from bot.core.supabase_client import get_supabase
from bot.utils.permissions import has_admin_rights, has_command_rights
from bot.utils.logger import get_logger

logger = get_logger("web")



class FeatureHubView(discord.ui.View):
    def __init__(self, bot: commands.Bot, server_id: int, web_base_url: str):
        super().__init__(timeout=300)
        self.bot = bot
        self.server_id = server_id
        self.web_base_url = web_base_url
        self.group = None
        self.feature = None
        self._refresh_items()

    def _embed(self) -> discord.Embed:
        if self.feature:
            feature = self.feature
            if feature.channel_label:
                action = f"Wähle unten den Zielkanal. Die Auswahl wird sofort gespeichert. Weitere Optionen findest du unter `{feature.command}`."
            elif feature.editor:
                action = "Öffne den Editor unten."
            else:
                action = f"Öffne das Dashboard oder verwende `{feature.command}` mit den gewünschten Optionen."
            return discord.Embed(title=f"{feature.icon} {feature.name}", description=f"{feature.description}\n\n{action}", color=discord.Color.green())
        return discord.Embed(
            title=self.group or "Server einrichten",
            description="Wähle die Funktion, die du einrichten möchtest." if self.group else "In welchem Bereich möchtest du etwas einrichten?",
            color=discord.Color.green(),
        )

    def _refresh_items(self):
        self.clear_items()
        groups = discord.ui.Select(placeholder="Bereich wählen", options=[
            discord.SelectOption(label=name, default=name == self.group) for name in SETUP_GROUPS
        ], row=0)
        groups.callback = self._choose_group
        self.add_item(groups)
        if self.group:
            features = discord.ui.Select(placeholder="Funktion wählen", options=[
                discord.SelectOption(label=f.name, emoji=f.icon, value=f.key, description=f.description, default=f == self.feature)
                for f in SETUP_GROUPS[self.group]
            ], row=1)
            features.callback = self._choose_feature
            self.add_item(features)
        if self.feature and self.feature.channel_label:
            channels = discord.ui.ChannelSelect(placeholder=self.feature.channel_label, channel_types=[discord.ChannelType.text], row=2)
            channels.callback = self._choose_channel
            self.add_item(channels)
        elif self.feature and self.feature.editor:
            button = discord.ui.Button(label="In Discord öffnen", style=discord.ButtonStyle.primary, row=2)
            button.callback = self.open_bot_editor
            self.add_item(button)
        if self.web_base_url and (self.feature is None or self.feature.web):
            path = f"/{self.feature.key}" if self.feature else ""
            self.add_item(discord.ui.Button(label="Im Dashboard öffnen", row=3,
                url=f"{self.web_base_url}/dashboard/setup{path}?server_id={self.server_id}"))

    async def _choose_group(self, interaction):
        self.group = interaction.data["values"][0]
        self.feature = None
        self._refresh_items()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    async def _choose_feature(self, interaction):
        key = interaction.data["values"][0]
        self.feature = next(f for f in SETUP_GROUPS[self.group] if f.key == key)
        self._refresh_items()
        await interaction.response.edit_message(embed=self._embed(), view=self)

    async def _choose_channel(self, interaction):
        channel = interaction.guild.get_channel(int(interaction.data["values"][0]))
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("Dieser Textkanal ist nicht mehr verfügbar.", ephemeral=True)
            return
        await self.open_bot_editor(interaction, channel)

    async def open_bot_editor(self, interaction, *args):
        feature = self.feature
        permission = "discord." + feature.command.lstrip("/").replace(" ", ".")
        if (str(interaction.guild_id) != str(self.server_id)
                or not has_command_rights(interaction, permission)):
            await interaction.response.send_message("Keine Berechtigung für diese Einrichtung.", ephemeral=True)
            return
        cog = self.bot.get_cog(feature.cog)
        command = getattr(cog, feature.editor, None)
        if command is None:
            await interaction.response.send_message(f"Der Editor ist gerade nicht verfügbar. Nutze `{feature.command}`.", ephemeral=True)
            return
        try:
            interaction.extras["_inselbot_permission"] = permission
            await command.callback(cog, interaction, *args)
        except Exception:
            logger.exception("Einrichtung für %s konnte nicht geöffnet werden", feature.key)
            send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            await send(f"Einrichtung derzeit nicht verfügbar. Versuche es erneut mit `{feature.command}`.", ephemeral=True)
        finally:
            interaction.extras.pop("_inselbot_permission", None)


# ── WebAdmin Setup View ───────────────────────────────────────────────────────

class WebAdminSetupView(discord.ui.View):
    """
    Lets admins choose which roles receive full WebAdmin access
    (see all tickets + all applications) for this server.
    Saves web_admin_role_ids to both ticket_servers and application_servers.
    """

    def __init__(self, guild_id: int, current_ticket_admin_ids: list[str],
                 current_app_admin_ids: list[str], *, tickets_available: bool, apps_available: bool):
        super().__init__(timeout=300)
        self.guild_id = str(guild_id)
        self.tickets_available = tickets_available
        self.apps_available = apps_available
        self.ticket_admin_ids  = list(current_ticket_admin_ids)
        self.app_admin_ids     = list(current_app_admin_ids)
        self._rebuild()

    def _build_embed(self) -> discord.Embed:
        e = discord.Embed(
            title="🌐 Web-Dashboard – WebAdmin Einstellungen",
            description=(
                "Wähle pro Bereich die Rollen, die im Dashboard alle Einträge sehen dürfen. "
                "Übernimm die Auswahl mit **Speichern**."
            ),
            color=discord.Color.blurple(),
        )
        ticket_val = (
            ", ".join(f"<@&{r}>" for r in self.ticket_admin_ids)
            if self.ticket_admin_ids else "*keine*"
        )
        app_val = (
            ", ".join(f"<@&{r}>" for r in self.app_admin_ids)
            if self.app_admin_ids else "*keine*"
        )
        e.add_field(name="🎫 WebAdmin Rollen (Tickets)",     value=ticket_val if self.tickets_available else "Zuerst `/ticket setup` öffnen.", inline=False)
        e.add_field(name="⛏️ WebAdmin Rollen (Bewerbungen)", value=app_val if self.apps_available else "Zuerst `/bewerbung setup` öffnen.",   inline=False)
        return e

    def _rebuild(self):
        self.clear_items()

        ticket_sel = discord.ui.RoleSelect(
            placeholder="🎫 WebAdmin-Rollen für Tickets wählen…",
            min_values=0, max_values=10, row=0, disabled=not self.tickets_available,
        )
        ticket_sel.callback = self._ticket_roles
        self.add_item(ticket_sel)

        app_sel = discord.ui.RoleSelect(
            placeholder="⛏️ WebAdmin-Rollen für Bewerbungen wählen…",
            min_values=0, max_values=10, row=1, disabled=not self.apps_available,
        )
        app_sel.callback = self._app_roles
        self.add_item(app_sel)

        save_btn = discord.ui.Button(
            label="💾 Speichern",
            style=discord.ButtonStyle.success,
            row=2, disabled=not (self.tickets_available or self.apps_available),
        )
        save_btn.callback = self._save
        self.add_item(save_btn)

    async def _ticket_roles(self, interaction: discord.Interaction):
        self.ticket_admin_ids = interaction.data.get("values", [])
        await interaction.response.edit_message(embed=self._build_embed(), view=self)

    async def _app_roles(self, interaction: discord.Interaction):
        self.app_admin_ids = interaction.data.get("values", [])
        await interaction.response.edit_message(embed=self._build_embed(), view=self)

    async def _save(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            supabase = get_supabase()
            ticket_ids_str = ",".join(self.ticket_admin_ids)
            app_ids_str    = ",".join(self.app_admin_ids)

            if self.tickets_available:
                supabase.table("ticket_servers").update({"web_admin_role_ids": ticket_ids_str}).eq("server_id", self.guild_id).execute()
            if self.apps_available:
                supabase.table("application_servers").update({"web_admin_role_ids": app_ids_str}).eq("server_id", self.guild_id).execute()

            embed = self._build_embed()
            embed.title = "✅ WebAdmin-Einstellungen gespeichert!"
            embed.color = discord.Color.green()
            embed.description = None
            await interaction.edit_original_response(embed=embed, view=None)
        except Exception as e:
            logger.error(f"[WebAdminSetupView._save] {e}")
            await interaction.followup.send(f"❌ Fehler: {e}", ephemeral=True)


# ── Cog ───────────────────────────────────────────────────────────────────────

class WebCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    web = app_commands.Group(
        name= "web",
        description="Web System"
    )

    @web.command(name="berechtigungen", description="Öffne die Rollenrechte im Dashboard")
    @app_commands.guild_only()
    async def role_permissions(self, interaction: discord.Interaction):
        if not has_admin_rights(interaction):
            await interaction.response.send_message("Keine Berechtigung.", ephemeral=True)
            return
        base_url = os.getenv("WEB_BASE_URL", "").rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            await interaction.response.send_message("Die Dashboard-URL ist nicht konfiguriert.", ephemeral=True)
            return
        view = discord.ui.View()
        view.add_item(discord.ui.Button(
            label="Rollenrechte öffnen",
            url=f"{base_url}/dashboard/setup/role-permissions?server_id={interaction.guild_id}",
        ))
        await interaction.response.send_message("Bot-Berechtigungen für diesen Server", view=view, ephemeral=True)

    @app_commands.command(name="setup", description="Öffne die Einrichtung für diesen Server")
    @app_commands.guild_only()
    async def server_setup(self, interaction: discord.Interaction):
        await self.web_features.callback(self, interaction)

    @web.command(
        name="features",
        description="Öffne die zentrale Einrichtung und Bearbeitung aller Features"
    )
    async def web_features(self, interaction: discord.Interaction):
        """A single Discord entry point which keeps setup and later edits together."""
        if not interaction.guild_id or not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        base_url = os.getenv("WEB_BASE_URL", "").rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            base_url = ""

        view = FeatureHubView(self.bot, interaction.guild_id, base_url)
        await interaction.response.send_message(
            embed=view._embed(),
            view=view,
            ephemeral=True,
        )

    @web.command(
        name="setup",
        description="Konfiguriere Web-Dashboard Berechtigungen (WebAdmin-Rollen)"
    )
    async def web_setup(self, interaction: discord.Interaction):
        if not interaction.guild_id or not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return

        await interaction.response.defer(ephemeral=True)

        try:
            supabase  = get_supabase()
            server_id = str(interaction.guild_id)

            # ── Load current WebAdmin IDs ─────────────────────────────────────
            def _parse(raw) -> list[str]:
                if not raw:
                    return []
                if isinstance(raw, list):
                    return [str(r) for r in raw if r]
                return [r.strip() for r in str(raw).split(",") if r.strip()]

            ticket_cfg = supabase.table("ticket_servers").select("web_admin_role_ids")\
                .eq("server_id", server_id).execute()
            current_ticket_admins = _parse(
                ticket_cfg.data[0].get("web_admin_role_ids") if ticket_cfg.data else ""
            )

            app_cfg = supabase.table("application_servers").select("web_admin_role_ids")\
                .eq("server_id", server_id).execute()
            current_app_admins = _parse(
                app_cfg.data[0].get("web_admin_role_ids") if app_cfg.data else ""
            )

            setup_view = WebAdminSetupView(
                guild_id=interaction.guild_id,
                current_ticket_admin_ids=current_ticket_admins,
                current_app_admin_ids=current_app_admins,
                tickets_available=bool(ticket_cfg.data), apps_available=bool(app_cfg.data),
            )
            await interaction.followup.send(embed=setup_view._build_embed(), view=setup_view, ephemeral=True)

        except Exception as e:
            logger.error(f"[web_setup] {e}")
            await interaction.followup.send(f"❌ Fehler: {e}", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(WebCog(bot))
