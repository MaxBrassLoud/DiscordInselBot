import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from bot.features.stream_notifications.cog import (
    canonical_stream_url,
    parse_stream_url,
    same_stream,
)
from bot.features.stream_notifications.detector import StreamDetector
from bot.features.stream_notifications.manager import initial_invitation_status
from bot.features.stream_notifications.manager import StreamAccountManager
from bot.features.stream_notifications import service
from bot.features.stream_notifications.service import _live_embed, _offline_embed


class StreamNotifierUrlTests(unittest.TestCase):
    def test_accepts_supported_channel_urls(self):
        self.assertEqual(parse_stream_url("twitch.tv/OpenAI_Dev"), ("twitch", "openai_dev"))
        self.assertEqual(parse_stream_url("https://www.youtube.com/@OpenAI"), ("youtube", "openai"))
        self.assertEqual(
            parse_stream_url("https://youtube.com/channel/UCabcdefghijklmnopqrstuv"),
            ("youtube", "UCabcdefghijklmnopqrstuv"),
        )

    def test_rejects_spoofed_hosts_and_video_urls(self):
        self.assertEqual(parse_stream_url("https://evil.test/youtube.com/@OpenAI"), (None, None))
        self.assertEqual(parse_stream_url("https://twitch.tv/directory"), (None, None))
        self.assertEqual(parse_stream_url("https://youtube.com/watch?v=abc"), (None, None))

    def test_keeps_legacy_youtube_custom_url(self):
        platform, account_id = parse_stream_url("https://youtube.com/c/YouTubeCreators")
        self.assertEqual((platform, account_id), ("youtube", "YouTubeCreators"))
        self.assertEqual(
            canonical_stream_url("https://youtube.com/c/YouTubeCreators?foo=bar", platform, account_id),
            "https://www.youtube.com/c/YouTubeCreators",
        )

    def test_channel_id_comparison_respects_case(self):
        existing = {"platform": "youtube", "account_id": "UCAbCdEfGhIjKlMnOpQrStUv"}
        self.assertTrue(same_stream("youtube", "UCAbCdEfGhIjKlMnOpQrStUv", existing))
        self.assertFalse(same_stream("youtube", "UCabcdefghijklmnopqrstuv", existing))


class StreamNotifierStateTests(unittest.TestCase):
    def test_external_channels_start_active(self):
        self.assertEqual(initial_invitation_status(None), "accepted")
        self.assertEqual(initial_invitation_status("123"), "pending")

    def test_upcoming_stream_is_not_live(self):
        upcoming = StreamDetector.from_info({"live_status": "is_upcoming", "title": "Soon"}, "https://example.test")
        live = StreamDetector.from_info({"live_status": "is_live", "title": "Now"}, "https://example.test")
        self.assertFalse(upcoming.is_live)
        self.assertTrue(live.is_live)

    def test_platform_offline_responses_are_not_errors(self):
        self.assertTrue(StreamDetector._is_not_live_error(Exception("The channel is not currently live")))
        self.assertFalse(StreamDetector._is_not_live_error(Exception("network connection refused")))

    def test_recognises_concrete_replay_urls_but_not_channel_urls(self):
        self.assertTrue(StreamDetector.is_recording_url("youtube", "https://www.youtube.com/watch?v=abc"))
        self.assertTrue(StreamDetector.is_recording_url("twitch", "https://www.twitch.tv/example/videos/123"))
        self.assertFalse(StreamDetector.is_recording_url("youtube", "https://www.youtube.com/@example"))
        self.assertFalse(StreamDetector.is_recording_url("twitch", "https://www.twitch.tv/example"))

    def test_live_and_offline_embeds_keep_the_message_lifecycle_clear(self):
        account = {
            "platform": "youtube",
            "account_id": "example",
            "account_name": "Example",
            "last_stream_url": "https://www.youtube.com/watch?v=abc",
            "last_stream_title": "Test Stream",
            "last_stream_started_at": "2026-01-01T12:00:00+00:00",
            "live_since": "2026-01-01T12:00:00+00:00",
            "stream_ended_at": "2026-01-01T13:05:00+00:00",
            "last_viewer_count": 42,
            "recording_url": "https://www.youtube.com/watch?v=abc",
        }
        status = StreamDetector.from_info(
            {
                "live_status": "is_live",
                "title": "Test Stream",
                "concurrent_view_count": 42,
                "webpage_url": account["last_stream_url"],
                "extractor_key": "Youtube",
            },
            account["last_stream_url"],
        )
        live = _live_embed(account, status, None, account["live_since"])
        offline = _offline_embed(account, None)
        self.assertEqual(live.colour.value, discord.Color.red().value)
        self.assertTrue(any(field.name == "Aktuelle Zuschauer" for field in live.fields))
        self.assertEqual(offline.colour.value, discord.Color.dark_grey().value)
        self.assertTrue(any(field.name == "Aufzeichnung" for field in offline.fields))


class StreamNotifierLiveMessageLifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.account = {
            "id": 17,
            "guild_id": "42",
            "platform": "twitch",
            "account_id": "example",
            "account_name": "Example",
            "stream_url": "https://www.twitch.tv/example",
            "alert_enabled": True,
        }
        self.status = SimpleNamespace(
            url="https://www.twitch.tv/example",
            title="Test stream",
            viewer_count=42,
            thumbnail=None,
        )

    async def test_live_transition_claims_before_sending_and_persists_message_ids(self):
        events = []
        updates = []
        guild = MagicMock()
        channel = MagicMock()
        guild.get_channel.return_value = channel
        message = SimpleNamespace(id=1234, channel=SimpleNamespace(id=5678))

        async def manager_call(method, *args, **kwargs):
            if method is StreamAccountManager.claim_live_transition:
                events.append("claim")
                return True
            self.assertIs(method, StreamAccountManager.update_account)
            events.append("save")
            updates.append(args[1])
            return True

        async def send_live_alert(*args, **kwargs):
            events.append("send")
            return message

        with (
            patch.object(service, "_manager_call", new=manager_call),
            patch.object(service, "_guild_and_member", return_value=(guild, None)),
            patch.object(service, "_get_config", new=AsyncMock(return_value={"enabled": True, "channel_id": "9"})),
            patch.object(service, "_send_live_alert", new=send_live_alert),
        ):
            await service.handle_live_transition(MagicMock(), self.account, self.status)

        self.assertEqual(events, ["claim", "send", "save"])
        self.assertEqual(updates[0]["live_message_id"], "1234")
        self.assertEqual(updates[0]["live_message_channel_id"], "5678")

    async def test_rejected_transition_never_sends_a_second_live_message(self):
        send_live_alert = AsyncMock()

        async def manager_call(method, *args, **kwargs):
            self.assertIs(method, StreamAccountManager.claim_live_transition)
            return False

        with (
            patch.object(service, "_manager_call", new=manager_call),
            patch.object(service, "_send_live_alert", new=send_live_alert),
        ):
            await service.handle_live_transition(MagicMock(), self.account, self.status)

        send_live_alert.assert_not_awaited()

    async def test_offline_transition_clears_the_live_message_reference(self):
        updates = []
        offline_account = {
            **self.account,
            "live_message_id": "1234",
            "live_message_channel_id": "5678",
            "live_since": "2026-01-01T12:00:00+00:00",
        }

        async def manager_call(method, *args, **kwargs):
            self.assertIs(method, StreamAccountManager.update_account)
            updates.append(args[1])
            return True

        with (
            patch.object(service, "_manager_call", new=manager_call),
            patch.object(service, "_guild_and_member", return_value=(None, None)),
            patch.object(service, "_fetch_live_message", new=AsyncMock(return_value=None)),
        ):
            await service.handle_offline_transition(MagicMock(), offline_account)

        self.assertIsNone(updates[0]["live_message_id"])
        self.assertIsNone(updates[0]["live_message_channel_id"])


if __name__ == "__main__":
    unittest.main()
