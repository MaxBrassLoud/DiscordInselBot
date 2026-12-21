"""Read embed media, refreshing stale Discord attachments via their source message."""

import re
import logging
from urllib.parse import urlsplit

import aiohttp
import discord

logger = logging.getLogger("media.download")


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
            logger.warning(
                "[media_exportieren] Abgelaufener Discord-Link aus Nachricht %s; "
                "kein abrufbarer Anhang in der Originalnachricht gefunden",
                message.id,
            )
            raise
        return content


async def _read_source_attachment(bot, message, url, source_cache):
    parsed = urlsplit(url)
    if parsed.hostname not in {"cdn.discordapp.com", "media.discordapp.net"}:
        return None
    attachment_path = re.fullmatch(r"/attachments/(\d+)/(\d+)/[^/]+", parsed.path)
    if attachment_path is None:
        logger.warning("[media_exportieren] Unbekanntes Discord-CDN-URL-Format in Nachricht %s", message.id)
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
                logger.warning("[media_exportieren] Original-Link in Nachricht %s ist ungültig", message.id)
                continue
            guild_id, source_channel_id, message_id = map(int, original.groups())
            if guild_id != message.guild.id or source_channel_id != channel_id:
                logger.warning(
                    "[media_exportieren] Original-Link in Nachricht %s passt nicht zum Discord-Anhang",
                    message.id,
                )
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
                attachment_found = False
                for attachment in source.attachments:
                    if attachment.id == attachment_id:
                        attachment_found = True
                        return await attachment.read()
                if not attachment_found:
                    logger.warning(
                        "[media_exportieren] Anhang %s fehlt in Originalnachricht %s/%s",
                        attachment_id, channel_id, message_id,
                    )
            except discord.NotFound:
                logger.warning(
                    "[media_exportieren] Originalkanal oder Originalnachricht %s/%s existiert nicht mehr",
                    channel_id, message_id,
                )
                source_cache[key] = None
            except discord.Forbidden:
                logger.warning(
                    "[media_exportieren] Kein Zugriff auf Originalkanal oder Originalnachricht %s/%s",
                    channel_id, message_id,
                )
                source_cache[key] = None
            except discord.HTTPException as error:
                logger.warning(
                    "[media_exportieren] Originalnachricht %s konnte nicht geladen werden (HTTP %s)",
                    message_id, error.status,
                )
                return None
    return None
