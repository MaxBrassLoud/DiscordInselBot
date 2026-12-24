import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from bot.features.voice import cog


class WhitelistTests(unittest.IsolatedAsyncioTestCase):
    def test_ids_support_json_and_legacy_rows(self):
        self.assertEqual(cog._whitelist_ids({}), set())
        self.assertEqual(cog._whitelist_ids({"whitelisted_user_ids": '["12", "12", 34]'}), {"12", "34"})
        self.assertEqual(cog._whitelist_ids({"whitelisted_user_ids": "invalid"}), set())

    def test_saved_ids_are_channel_scoped(self):
        with patch.object(cog, "_update_vc") as update:
            cog._set_whitelist({"id": 7}, {"34", "12"})
        update.assert_called_once_with(7, {"whitelisted_user_ids": ["12", "34"]})

    async def test_banned_member_cannot_be_added(self):
        interaction = MagicMock()
        interaction.guild.id = 1
        interaction.guild.get_member.return_value = MagicMock(bot=False)
        interaction.user = MagicMock()
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        interaction.data = {"values": ["42"]}
        row = {"id": 7, "server_id": "1", "owner_id": "2", "is_open": False,
               "access_role_id": "3", "banned_user_ids": [{"user_id": "42"}]}
        with patch.object(cog, "_get_config", return_value={ "allowed_role_ids": "" }), \
             patch.object(cog, "_get_vc_by_main", return_value=row), \
             patch.object(cog, "_can_manage", return_value=True), \
             patch.object(cog, "_grant_access", new_callable=AsyncMock) as grant, \
             patch.object(cog, "_set_whitelist") as save:
            await cog._WhitelistView("10")._selected(interaction, "add")
        grant.assert_not_awaited()
        save.assert_not_called()
        interaction.followup.send.assert_awaited_once()

    async def test_stale_view_requires_current_permission(self):
        interaction = MagicMock()
        interaction.guild.id = 1
        interaction.response.defer = AsyncMock()
        interaction.followup.send = AsyncMock()
        row = {"id": 7, "server_id": "1", "is_open": False}
        with patch.object(cog, "_get_config", return_value={"allowed_role_ids": ""}), \
             patch.object(cog, "_get_vc_by_main", return_value=row), \
             patch.object(cog, "_can_manage", return_value=False), \
             patch.object(cog, "_set_whitelist") as save:
            await cog._WhitelistView("10")._selected(interaction, "add")
        save.assert_not_called()
        interaction.followup.send.assert_awaited_once()
