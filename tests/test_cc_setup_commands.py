import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands

from bot.features.cc_announcements.cog import CCAnnouncementCog
from bot.features.cc_insel.cog import CCInselSetupCog, CCInselSetupModal
from bot.features.cc_setup_link import send_setup_link


class CCSetupCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_both_setup_commands_register_independently(self):
        bot = commands.Bot(command_prefix="!", intents=discord.Intents.default())
        try:
            await bot.add_cog(CCInselSetupCog())
            await bot.add_cog(CCAnnouncementCog(bot))
            self.assertIsNotNone(bot.tree.get_command("cc_insel").get_command("setup"))
            self.assertIsNotNone(bot.tree.get_command("cc_ankuendigungen").get_command("setup"))
        finally:
            await bot.close()

    async def test_setup_link_points_to_own_server_page(self):
        interaction = MagicMock()
        interaction.guild_id = 1253751493513969735
        interaction.user.guild_permissions.administrator = True
        interaction.response.send_message = AsyncMock()
        with patch.dict(os.environ, {"WEB_BASE_URL": "https://insel.example/"}):
            await send_setup_link(interaction, path="cc-announcements", title="CC-Ankündigungen")
        kwargs = interaction.response.send_message.await_args.kwargs
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(
            kwargs["view"].children[0].url,
            "https://insel.example/dashboard/setup/cc-announcements?server_id=1253751493513969735",
        )

    async def test_ticket_modal_saves_secret_without_showing_existing_value(self):
        modal = CCInselSetupModal(1253751493513969735, {"signing_secret": "stored-secret"})
        self.assertNotEqual(modal.secret.default, "stored-secret")
        modal.mode._value = "test"
        interaction = MagicMock()
        interaction.guild_id = 1253751493513969735
        interaction.user.guild_permissions.administrator = True
        interaction.response.send_message = AsyncMock()
        with patch("bot.features.cc_insel.cog._save_config") as save:
            await modal.on_submit(interaction)
        saved = save.call_args.args[0]
        self.assertEqual(saved["signing_secret"], "stored-secret")
        self.assertTrue(saved["ticket_enabled"])
        self.assertTrue(saved["test_mode"])

    async def test_announcement_command_saves_source_server_and_target(self):
        bot = MagicMock()
        cog = CCAnnouncementCog(bot)
        interaction = MagicMock()
        interaction.guild_id = 1253751493513969735
        interaction.user.guild_permissions.administrator = True
        interaction.response.send_message = AsyncMock()
        target = SimpleNamespace(id=1478439413636927601, guild=SimpleNamespace(id=interaction.guild_id))
        with patch("bot.features.cc_announcements.cog._read_config", return_value={}), \
             patch("bot.features.cc_announcements.cog._save_config") as save:
            await cog.announcement_setup.callback(
                cog, interaction, quellserver_ids="1253751493513969735",
                updates_zielkanal=target, aktiv=True,
            )
        saved = save.call_args.args[0]
        self.assertEqual(saved["allowed_source_guild_ids"], "1253751493513969735")
        self.assertEqual(saved["updates_target_channel_id"], "1478439413636927601")
        self.assertTrue(saved["enabled"])


if __name__ == "__main__":
    unittest.main()
