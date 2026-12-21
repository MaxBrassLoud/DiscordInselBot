"""Read embed media, refreshing stale Discord attachments via their source message."""

import re
from urllib.parse import urlsplit

import aiohttp
import discord


async def read_embed_media(session, bot, message, url, source_cache):
    try:
        async with session.get(url) as response:
            response.raise_for_status()
            return await response.read()
    except aiohttp.ClientResponseError as error:
        if error.status not in {403, 404}:
            raise
        content = await _read_source_attachment(bot, message, url, source_cache)
        if content is None:
            raise
        return content


async def _read_source_attachment(bot, message, url, source_cache):
    parsed = urlsplit(url)
    if parsed.hostname not in {"cdn.discordapp.com", "media.discordapp.net"}:
        return None
    attachment_path = re.fullmatch(r"/attachments/(\d+)/(\d+)/[^/]+", parsed.path)
    if attachment_path is None:
        return None
    channel_id, attachment_id = map(int, attachment_path.groups())

    for embed in message.embeds:
        for field in embed.fields:
            if field.name != "🔗 Nachricht":
                continue
            original = re.search(
                r"https://(?:www\.)?discord\.com/channels/(\d+)/(\d+)/(\d+)(?=[)\s]|$)",
                field.value,
            )
            if original is None:
                continue
            guild_id, source_channel_id, message_id = map(int, original.groups())
            if guild_id != message.guild.id or source_channel_id != channel_id:
                continue

            key = (channel_id, message_id)
            try:
                if key not in source_cache:
                    channel = bot.get_channel(channel_id)
                    if channel is None:
                        channel = await bot.fetch_channel(channel_id)
                    if getattr(getattr(channel, "guild", None), "id", None) != guild_id:
                        return None
                    source_cache[key] = await channel.fetch_message(message_id)
                source = source_cache[key]
                if source is None:
                    continue
                for attachment in source.attachments:
                    if attachment.id == attachment_id:
                        return await attachment.read()
            except (discord.NotFound, discord.Forbidden):
                source_cache[key] = None
            except discord.HTTPException:
                # Preserve the original HTTP failure; a later export may retry.
                return None
    return None
