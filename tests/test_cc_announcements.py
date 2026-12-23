import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from bot.features.cc_announcements.cog import CCAnnouncementCog


ORIGIN_GUILD = 1253751493513969735
DESTINATION_GUILD = 1453751493513969735
ORIGIN_SURVIVAL_CHANNEL = 1553751493513969735
ORIGIN_MESSAGE = 1593751493513969735
TARGET_SURVIVAL_CHANNEL = 1653751493513969735
SURVIVAL_ROLE = 1753751493513969735
EVENT_ROLE = 1853751493513969735


def make_message(*, origin_guild=ORIGIN_GUILD, crossposted=True, content="Server Event", embeds=None):
    roles = {
        SURVIVAL_ROLE: SimpleNamespace(id=SURVIVAL_ROLE, mention=f"<@&{SURVIVAL_ROLE}>"),
        EVENT_ROLE: SimpleNamespace(id=EVENT_ROLE, mention=f"<@&{EVENT_ROLE}>"),
    }
    guild = SimpleNamespace(id=DESTINATION_GUILD, get_role=roles.get)
    channel = SimpleNamespace(id=TARGET_SURVIVAL_CHANNEL, send=AsyncMock())
    return SimpleNamespace(
        id=1953751493513969735,
        guild=guild,
        channel=channel,
        flags=discord.MessageFlags._from_value(1 << 1 if crossposted else 0),
        reference=SimpleNamespace(guild_id=origin_guild, channel_id=ORIGIN_SURVIVAL_CHANNEL,
                                  message_id=ORIGIN_MESSAGE),
        content=content,
        embeds=embeds or [],
    )


def config():
    return {
        "enabled": True,
        "allowed_source_guild_ids": str(ORIGIN_GUILD),
        "survival_events_source_channel_id": str(ORIGIN_SURVIVAL_CHANNEL),
        "survival_events_target_channel_id": str(TARGET_SURVIVAL_CHANNEL),
        "survival_role_id": str(SURVIVAL_ROLE),
        "cc_events_role_id": str(EVENT_ROLE),
        "world_event_keywords": "OneBlock-Event",
        "survival_update_keywords": "Survival",
    }


class CCAnnouncementCrosspostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.cog = CCAnnouncementCog(MagicMock())
        self.cog._config = AsyncMock(return_value=config())

    async def test_server_crosspost_gets_only_a_role_ping_under_original(self):
        message = make_message()
        with patch("bot.features.cc_announcements.cog._claim", return_value=True) as claim:
            await self.cog.on_message(message)
        claim.assert_called_once_with(str(DESTINATION_GUILD), str(ORIGIN_MESSAGE))
        message.channel.send.assert_awaited_once()
        args, kwargs = message.channel.send.await_args
        self.assertEqual(args, (f"<@&{SURVIVAL_ROLE}>",))
        self.assertEqual(kwargs["allowed_mentions"].roles[0].id, SURVIVAL_ROLE)

    async def test_other_source_server_and_ordinary_messages_are_ignored(self):
        for message in (make_message(origin_guild=9993751493513969735),
                        make_message(crossposted=False)):
            with patch("bot.features.cc_announcements.cog._claim") as claim:
                await self.cog.on_message(message)
            claim.assert_not_called()
            message.channel.send.assert_not_awaited()

    async def test_world_event_in_embed_takes_event_role(self):
        embed = discord.Embed(description="Das OneBlock-Event startet bald")
        message = make_message(content="", embeds=[embed])
        with patch("bot.features.cc_announcements.cog._claim", return_value=True):
            await self.cog.on_message(message)
        message.channel.send.assert_awaited_once()
        self.assertEqual(message.channel.send.await_args.args, (f"<@&{EVENT_ROLE}>",))

    async def test_claimed_message_is_not_pinged_again(self):
        message = make_message()
        with patch("bot.features.cc_announcements.cog._claim", return_value=False):
            await self.cog.on_message(message)
        message.channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
