import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bot.features.stream_notifications.manager import StreamAccountManager
from bot.utils import status_nicknames as nick


class StatusNicknameTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_has_priority_and_wait_returns_after_stream(self):
        state = {"stream": None, "wait": {"active": True, "original_nick": None, "applied_nick": None}}
        member = SimpleNamespace(id=2, guild=SimpleNamespace(id=1), nick="Max", name="Max")

        async def edit(*, nick, reason):
            member.nick = nick

        member.edit = edit

        def save_stream(value):
            state["stream"] = value.copy()
            return True

        def delete_stream(*args):
            state["stream"] = None
            return True

        def save_wait(guild, user, original, applied):
            state["wait"].update(original_nick=original, applied_nick=applied)

        with (
            patch.object(StreamAccountManager, "get_live_nickname_state", side_effect=lambda *a: state["stream"]),
            patch.object(StreamAccountManager, "save_live_nickname_state", side_effect=save_stream),
            patch.object(StreamAccountManager, "delete_live_nickname_state", side_effect=delete_stream),
            patch.object(nick, "_wait_state", side_effect=lambda *a: state["wait"]),
            patch.object(nick, "_save_wait_nick", side_effect=save_wait),
        ):
            self.assertTrue(await nick.sync_status_nickname(member, waiting=True))
            self.assertEqual(member.nick, "🟠 Max")
            self.assertTrue(await nick.sync_status_nickname(member, live=True))
            self.assertEqual(member.nick, "🔴 Max")
            self.assertTrue(await nick.sync_status_nickname(member, live=False))
            self.assertEqual(member.nick, "🟠 Max")
            self.assertTrue(await nick.sync_status_nickname(member, live=True))
            self.assertEqual(member.nick, "🔴 Max")
            state["wait"]["active"] = False
            self.assertTrue(await nick.sync_status_nickname(member, waiting=False))
            self.assertEqual(member.nick, "🔴 Max")
            self.assertTrue(await nick.sync_status_nickname(member, live=False))
            self.assertEqual(member.nick, "Max")
