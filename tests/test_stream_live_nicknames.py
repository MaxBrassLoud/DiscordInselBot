import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bot.features.stream_notifications import service
from bot.features.stream_notifications.manager import StreamAccountManager
from bot.utils import status_nicknames


class Member:
    def __init__(self, nick=None):
        self.id = 7
        self.guild = SimpleNamespace(id=42)
        self.nick = nick
        self.edits = []

    @property
    def display_name(self):
        return self.nick or "AccountName"

    async def edit(self, *, nick, reason):
        self.edits.append(nick)
        self.nick = nick


class LiveNicknameTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.states = {}
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(status_nicknames, "_wait_state", return_value=None))
        self.stack.enter_context(patch.object(
            StreamAccountManager, "get_live_nickname_state",
            side_effect=lambda guild, user: self.states.get((guild, user)),
        ))

        def save(state):
            self.states[(state["guild_id"], state["user_id"])] = state.copy()
            return True

        def delete(guild, user):
            self.states.pop((guild, user), None)
            return True

        self.stack.enter_context(patch.object(StreamAccountManager, "save_live_nickname_state", side_effect=save))
        self.stack.enter_context(patch.object(StreamAccountManager, "delete_live_nickname_state", side_effect=delete))

    async def test_restores_original_nickname_after_restart(self):
        member = Member("MaxBrassLoud")
        self.assertTrue(await service._sync_live_nickname(member, True))
        self.assertEqual(member.nick, "🔴 MaxBrassLoud")
        self.assertTrue(self.states)
        # A fresh service call uses the persisted state.
        self.assertTrue(await service._sync_live_nickname(member, False))
        self.assertEqual(member.nick, "MaxBrassLoud")
        self.assertFalse(self.states)

    async def test_no_server_nickname_is_restored_to_none(self):
        member = Member()
        await service._sync_live_nickname(member, True)
        self.assertEqual(member.nick, "🔴 AccountName")
        await service._sync_live_nickname(member, False)
        self.assertIsNone(member.nick)

    async def test_long_nickname_is_restored_in_full(self):
        original = "😀" * 16
        member = Member(original)
        await service._sync_live_nickname(member, True)
        self.assertLessEqual(len(member.nick.encode("utf-16-le")) // 2, 32)
        await service._sync_live_nickname(member, False)
        self.assertEqual(member.nick, original)

    async def test_manual_changes_are_preserved(self):
        member = Member("Max")
        await service._sync_live_nickname(member, True)
        member.nick = "Neuer Name"
        await service._sync_live_nickname(member, True)
        self.assertEqual(member.nick, "🔴 Neuer Name")
        await service._sync_live_nickname(member, False)
        self.assertEqual(member.nick, "Neuer Name")

    async def test_failed_storage_does_not_change_nickname(self):
        member = Member("Max")
        with patch.object(StreamAccountManager, "save_live_nickname_state", return_value=False):
            self.assertFalse(await service._sync_live_nickname(member, True))
        self.assertEqual(member.nick, "Max")

    async def test_reconciliation_cleans_stale_member_and_keeps_other_live_channel(self):
        first = Member("🔴 Max")
        second = Member("🔴 Other")
        second.id = 8
        self.states[("42", "7")] = {
            "guild_id": "42", "user_id": "7", "original_nick": "Max", "applied_nick": "🔴 Max",
        }
        self.states[("42", "8")] = {
            "guild_id": "42", "user_id": "8", "original_nick": "Other", "applied_nick": "🔴 Other",
        }
        accounts = [
            {"guild_id": "42", "discord_user_id": "7", "is_live": False},
            {"guild_id": "42", "discord_user_id": "8", "is_live": False},
            {"guild_id": "42", "discord_user_id": "8", "is_live": True, "invitation_status": "accepted"},
        ]
        role = object()
        guild = SimpleNamespace(get_role=lambda role_id: role)
        add_role, remove_role = AsyncMock(), AsyncMock()
        with (
            patch.object(StreamAccountManager, "get_linked_accounts_for_reconciliation", return_value=accounts),
            patch.object(StreamAccountManager, "get_live_nickname_states", side_effect=lambda: list(self.states.values())),
            patch.object(service, "_guild_and_member", side_effect=lambda bot, guild_id, user_id: (guild, first if user_id == "7" else second)),
            patch.object(service, "_get_config", new=AsyncMock(return_value={"live_role_id": "9"})),
            patch.object(service, "_add_role", new=add_role),
            patch.object(service, "_remove_role", new=remove_role),
        ):
            await service.reconcile_live_members(object())
        self.assertEqual(first.nick, "Max")
        self.assertEqual(second.nick, "🔴 Other")
        remove_role.assert_awaited_once()
        add_role.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
