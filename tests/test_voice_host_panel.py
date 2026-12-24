import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bot.features.voice import cog


class VoiceHostPanelTests(unittest.IsolatedAsyncioTestCase):
    def test_wait_timestamp_uses_discord_rendering(self):
        value = cog._wait_timestamp("2026-01-01T00:00:00+00:00")
        self.assertIn("<t:1767225600:f>", value)
        self.assertIn("<t:1767225600:R>", value)
        self.assertEqual(cog._wait_timestamp(None), "wartet auf Freigabe")

    def test_only_host_or_admin_can_transfer(self):
        row = {"owner_id": "10"}
        host = SimpleNamespace(id=10, guild_permissions=SimpleNamespace(administrator=False))
        team = SimpleNamespace(id=11, guild_permissions=SimpleNamespace(administrator=False))
        admin = SimpleNamespace(id=12, guild_permissions=SimpleNamespace(administrator=True))
        self.assertTrue(cog._can_transfer_host(host, row))
        self.assertFalse(cog._can_transfer_host(team, row))
        self.assertTrue(cog._can_transfer_host(admin, row))

    async def test_transfer_is_only_in_authorized_menu(self):
        ordinary = {b.label for b in cog._VoiceManageMenu(False).children}
        host = {b.label for b in cog._VoiceManageMenu(False, True).children}
        self.assertNotIn("Host übergeben", ordinary)
        self.assertIn("Host übergeben", host)

    def test_panel_shows_waiter_and_other_members(self):
        members = [SimpleNamespace(id=1, display_name="A", mention="<@1>"),
                   SimpleNamespace(id=2, display_name="B", mention="<@2>")]
        guild = SimpleNamespace(id=9, get_channel=lambda _: SimpleNamespace(members=members))
        embed = cog.discord.Embed()
        with patch("bot.features.voice.inline_wait.channel_waiters", return_value=[
            {"user_id": "2", "created_at": "2026-01-01T00:00:00Z"}
        ]):
            cog._add_member_fields(embed, {"main_channel_id": "3", "is_open": False}, guild)
        value = embed.fields[0].value
        self.assertIn("🟠 <@2> · wartet seit", value)
        self.assertIn("<t:1767225600:R>", value)
        self.assertIn("• <@1>", value)
