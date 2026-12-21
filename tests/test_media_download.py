import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiohttp
import discord
import pytest

from bot.features.media.download import read_embed_media


def fixtures(status=404, url="https://cdn.discordapp.com/attachments/20/30/clip.mov?ex=old"):
    error = aiohttp.ClientResponseError(
        SimpleNamespace(real_url=url), (), status=status, message="Download failed",
    )
    response = SimpleNamespace(
        raise_for_status=Mock(side_effect=error if status != 200 else None),
        read=AsyncMock(return_value=b"download"),
    )
    context = AsyncMock()
    context.__aenter__.return_value = response
    session = SimpleNamespace(get=Mock(return_value=context))
    message = SimpleNamespace(
        id=50,
        guild=SimpleNamespace(id=10),
        embeds=[SimpleNamespace(fields=[SimpleNamespace(
            name="🔗 Nachricht", value="[Zum Original](https://discord.com/channels/10/20/40)",
        )])],
    )
    attachment = SimpleNamespace(id=30, read=AsyncMock(return_value=b"refreshed media"))
    channel = SimpleNamespace(
        guild=message.guild,
        fetch_message=AsyncMock(return_value=SimpleNamespace(attachments=[attachment])),
    )
    bot = SimpleNamespace(get_channel=Mock(return_value=channel), fetch_channel=AsyncMock())
    return session, bot, message, url, channel, error


def test_valid_download_needs_no_original_message():
    session, bot, message, url, _, _ = fixtures(status=200)
    assert asyncio.run(read_embed_media(session, bot, message, url, {})) == b"download"
    bot.get_channel.assert_not_called()


@pytest.mark.parametrize("status", [403, 404])
def test_expired_attachment_recovers_from_original_message_and_caches_lookup(status):
    session, bot, message, url, channel, _ = fixtures(status=status)

    async def run():
        cache = {}
        for _ in range(2):
            assert await read_embed_media(session, bot, message, url, cache) == b"refreshed media"

    asyncio.run(run())
    channel.fetch_message.assert_awaited_once_with(40)


@pytest.mark.parametrize("failure", [discord.NotFound, discord.Forbidden])
def test_unavailable_original_preserves_download_failure_and_caches_lookup(failure):
    session, bot, message, url, channel, error = fixtures()
    channel.fetch_message.side_effect = failure(SimpleNamespace(status=404, reason="Missing"), "missing")

    async def run():
        cache = {}
        for _ in range(2):
            with pytest.raises(aiohttp.ClientResponseError) as caught:
                await read_embed_media(session, bot, message, url, cache)
            assert caught.value is error

    asyncio.run(run())
    channel.fetch_message.assert_awaited_once()


@pytest.mark.parametrize("original", [
    "https://discord.com/channels/99/20/40",
    "https://discord.com/channels/10/99/40",
])
def test_original_must_match_export_guild_and_attachment_channel(original):
    session, bot, message, url, _, _ = fixtures()
    message.embeds[0].fields[0].value = f"[Zum Original]({original})"
    with pytest.raises(aiohttp.ClientResponseError):
        asyncio.run(read_embed_media(session, bot, message, url, {}))
    bot.get_channel.assert_not_called()


@pytest.mark.parametrize("status,url", [
    (404, "https://example.com/image.png"),
    (500, "https://cdn.discordapp.com/attachments/20/30/clip.mov"),
])
def test_external_or_server_error_does_not_trigger_discord_lookup(status, url):
    session, bot, message, url, _, _ = fixtures(status=status, url=url)
    with pytest.raises(aiohttp.ClientResponseError):
        asyncio.run(read_embed_media(session, bot, message, url, {}))
    bot.get_channel.assert_not_called()


def test_missing_cached_channel_is_fetched_and_attachment_id_must_match():
    session, bot, message, url, channel, _ = fixtures()
    bot.get_channel.return_value = None
    bot.fetch_channel.return_value = channel
    attachment = channel.fetch_message.return_value.attachments[0]
    attachment.id = 31
    with pytest.raises(aiohttp.ClientResponseError):
        asyncio.run(read_embed_media(session, bot, message, url, {}))
    bot.fetch_channel.assert_awaited_once_with(20)
    attachment.read.assert_not_awaited()
