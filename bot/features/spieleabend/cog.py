import discord
from discord.ext import commands, tasks
from discord import app_commands
from datetime import datetime, timezone

from bot.core.settings import get_settings, upsert_settings
from bot.core.supabase_client import get_supabase
from bot.core.guild_time import parse_stored_time
from bot.utils.permissions import has_command_rights
from bot.utils.logger import get_logger


from .views import SetupSpielabendView, SpielabendView
from .modal import SpielabendModal

logger = get_logger("spieleabend")


class SpielabendCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.check_reminders.start()

    def cog_unload(self):
        self.check_reminders.cancel()

    @commands.Cog.listener()
    async def on_ready(self):
        self.bot.add_view(SpielabendView())
        logger.info("✅ SpielabendView registriert")

    spieleabend_group = app_commands.Group(
        name="spieleabend",
        description="Spieleabend System"
    )

    @spieleabend_group.command(name="setup", description="Konfiguriere den Spieleabend Bot")
    async def setup_spieleabend(self, interaction: discord.Interaction):
        if not has_command_rights(interaction):
            await interaction.response.send_message("❌ Keine Berechtigung.", ephemeral=True)
            return
        settings = await get_settings(str(interaction.guild_id)) or {}
        editing = bool(settings.get("channel_id") or settings.get("ping_role_id"))
        embed = discord.Embed(
            title="✏️ Spieleabend bearbeiten" if editing else "⚙️ Spieleabend Bot Setup",
            description="Wähle die Einstellungen für den Spieleabend Bot aus. Bestehende Werte bleiben erhalten, bis du sie änderst:",
            color=discord.Color.blue()
        )
        embed.add_field(name="🔔 Ping Rolle",    value=f"<@&{settings['ping_role_id']}>" if settings.get("ping_role_id") else "*Nicht ausgewählt*", inline=False)
        embed.add_field(name="📢 Kanal",         value=f"<#{settings['channel_id']}>" if settings.get("channel_id") else "*Nicht ausgewählt*", inline=False)
        delete_roles = [r for r in str(settings.get("delete_role_ids") or "").split(",") if r]
        embed.add_field(name="🗑️ Lösch-Rollen", value=" ".join(f"<@&{r}>" for r in delete_roles) or "*Nicht ausgewählt*", inline=False)
        embed.set_footer(text="Wähle Ping-Rolle und Kanal. Lösch-Rollen sind optional.")
        await interaction.response.send_message(embed=embed, view=SetupSpielabendView(interaction.guild_id, settings), ephemeral=True)

    @spieleabend_group.command(name="bearbeiten", description="Bearbeite die Spieleabend-Einstellungen")
    async def spieleabend_bearbeiten(self, interaction: discord.Interaction):
        await self.setup_spieleabend.callback(self, interaction)

    @spieleabend_group.command(name="erstellen", description="Erstelle einen neuen Spieleabend")
    async def spieleabend(self, interaction: discord.Interaction):
        await interaction.response.send_modal(SpielabendModal(self.bot))

    @spieleabend_group.command(name="loeschen", description="Lösche einen Spieleabend")
    @app_commands.describe(spieleabend_id="Die ID des Spieleabends")
    async def spieleabend_loeschen(self, interaction: discord.Interaction, spieleabend_id: int):
        await interaction.response.defer(ephemeral=True)
        try:
            supabase = get_supabase()
            config = await get_settings(str(interaction.guild_id))
            if not config:
                await interaction.followup.send("❌ Keine Einstellungen gefunden!")
                return
            delete_role_ids = config.get("delete_role_ids", "").split(",")
            user_role_ids   = [str(r.id) for r in interaction.user.roles]
            has_permission  = (
                any(rid in delete_role_ids for rid in user_role_ids)
                or has_command_rights(interaction)
            )
            result = (supabase.table("game_nights").select("*").eq("guild_id", str(interaction.guild_id))
                      .eq("id", spieleabend_id).execute())
            if not result.data:
                await interaction.followup.send("❌ Spieleabend nicht gefunden!")
                return
            game_night = result.data[0]
            if str(interaction.user.id) == game_night["creator_id"]:
                has_permission = True
            if not has_permission:
                await interaction.followup.send("❌ Keine Berechtigung!")
                return
            try:
                channel = self.bot.get_channel(int(config["channel_id"]))
                message = await channel.fetch_message(int(game_night["message_id"]))
                await message.delete()
                thread = await self.bot.fetch_channel(int(game_night["thread_id"]))
                await thread.delete()
            except Exception:
                pass
            supabase.table("game_nights").delete().eq("guild_id", str(interaction.guild_id)).eq("id", spieleabend_id).execute()
            await interaction.followup.send("✅ Spieleabend gelöscht!")
        except Exception as e:
            await interaction.followup.send(f"❌ Fehler: {e}")

    @tasks.loop(minutes=1)
    async def check_reminders(self):
        try:
            supabase = get_supabase()
            now = datetime.now(timezone.utc)
            result = supabase.table("game_nights").select("*").execute()
            for gn in result.data:
                if not gn.get('zeitpunkt'):
                    continue
                zeitpunkt = parse_stored_time(gn['zeitpunkt'])
                time_diff = (zeitpunkt - now).total_seconds() / 60
                thread = self.bot.get_channel(int(gn['thread_id']))
                if not thread:
                    continue
                if 59 <= time_diff <= 61 and gn.get('vielleicht') and not gn.get('reminded_1h'):
                    mentions = " ".join([f"<@{uid}>" for uid in gn['vielleicht']])
                    await thread.send(f"⏰ **1 Stunde bis zum Start!**\n{mentions} - Habt ihr doch noch Zeit?")
                    supabase.table("game_nights").update({"reminded_1h": True}).eq("id", gn['id']).execute()
                if 9 <= time_diff <= 11 and gn.get('dabei') and not gn.get('reminded_10m'):
                    mentions = " ".join([f"<@{uid}>" for uid in gn['dabei']])
                    await thread.send(f"⏰ **10 Minuten bis zum Start!**\n{mentions}")
                    supabase.table("game_nights").update({"reminded_10m": True}).eq("id", gn['id']).execute()
                if -1 <= time_diff <= 1 and gn.get('dabei') and not gn.get('reminded_start'):
                    mentions = " ".join([f"<@{uid}>" for uid in gn['dabei']])
                    await thread.send(f"🎮 **Es geht los!**\n{mentions}")
                    supabase.table("game_nights").update({"reminded_start": True}).eq("id", gn['id']).execute()
        except Exception as e:
            logger.error(f"[check_reminders] Fehler: {e}")

    @check_reminders.before_loop
    async def before_reminders(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(SpielabendCog(bot))
