import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bot.features.voice import inline_wait
from bot.features.voice.cog import VoicePanelView, _VoiceManageMenu


class InlineWaitTests(unittest.IsolatedAsyncioTestCase):
    async def test_controls_are_compact(self):
        self.assertEqual(
            {item.custom_id for item in VoicePanelView().children},
            {"vpc_toggle_private", "vpc_manage"},
        )
        self.assertEqual(len(_VoiceManageMenu(True).children), 3)
        self.assertEqual(len(_VoiceManageMenu(False).children), 5)

    def test_restore_preserves_existing_server_flags(self):
        self.assertEqual(
            inline_wait.restore_flags({"was_muted": True, "was_deafened": False}),
            {"deafen": False},
        )
        self.assertEqual(
            inline_wait.restore_flags({"was_muted": True, "was_deafened": True}), {}
        )

    async def test_private_join_is_restricted_and_recorded(self):
        manager = inline_wait.InlineWaitingRoom()
        channel = SimpleNamespace(id=10)
        guild = SimpleNamespace(id=1)
        after = SimpleNamespace(channel=channel, mute=False, deaf=True)
        member = SimpleNamespace(id=2, guild=guild, voice=after, bot=False, edit=AsyncMock())
        manager.post_request = AsyncMock()
        row = {"id": 3, "is_open": False, "access_role_id": "4"}
        with patch.object(inline_wait, "_state", return_value=None), \
             patch.object(inline_wait, "sync_status_nickname", new_callable=AsyncMock), \
             patch.object(inline_wait, "_save") as save, \
             patch.object(manager.voice, "_get_vc_by_main", return_value=row), \
             patch.object(manager.voice, "_get_config", return_value={"allowed_role_ids": ""}), \
             patch.object(manager.voice, "_can_manage", return_value=False), \
             patch.object(manager.voice, "_is_banned", return_value=False), \
             patch.object(manager.voice, "_is_rejected", return_value=False), \
             patch.object(manager.voice, "_has_access_role", return_value=False), \
             patch.object(manager.voice, "_whitelist_ids", return_value=set()):
            await manager.channel_changed(member, SimpleNamespace(channel=None), after)
        state = save.call_args.args[0]
        self.assertFalse(state["was_muted"])
        self.assertTrue(state["was_deafened"])
        member.edit.assert_awaited_once()
        self.assertTrue(member.edit.call_args.kwargs["mute"])
        self.assertTrue(member.edit.call_args.kwargs["deafen"])
        manager.post_request.assert_awaited_once()

    async def test_disconnect_keeps_restore_record(self):
        manager = inline_wait.InlineWaitingRoom()
        guild = SimpleNamespace(id=1)
        member = SimpleNamespace(id=2, guild=guild)
        state = {"server_id": "1", "user_id": "2", "channel_id": "10",
                 "active": True, "request_message_id": "11"}
        manager.close_message = AsyncMock()
        with patch.object(inline_wait, "_state", return_value=state), \
             patch.object(inline_wait, "sync_status_nickname", new_callable=AsyncMock), \
             patch.object(inline_wait, "_inactive") as inactive, \
             patch.object(inline_wait, "_delete") as delete:
            await manager.channel_changed(
                member, SimpleNamespace(channel=SimpleNamespace(id=10)), SimpleNamespace(channel=None)
            )
        inactive.assert_called_once_with(state)
        delete.assert_not_called()

    async def test_failed_restore_keeps_record(self):
        manager = inline_wait.InlineWaitingRoom()
        member = SimpleNamespace(voice=None, edit=AsyncMock())
        with patch.object(inline_wait, "_delete") as delete:
            self.assertFalse(await manager.restore(member, {"was_muted": False, "was_deafened": False}))
        delete.assert_not_called()
