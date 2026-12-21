"""Persistent, compact image storage for Discord media and ticket messages."""

from __future__ import annotations

import asyncio
import io
import threading
from pathlib import PurePosixPath

from PIL import Image, ImageOps, ImageSequence

from bot.core.supabase_client import get_service_supabase
from bot.utils.logger import get_logger

logger = get_logger("media.storage")
logger.setLevel("INFO")

BUCKET_NAME = "discord-media"
MAX_IMAGE_DIMENSION = 2560
WEBP_QUALITY = 86
_bucket_lock = threading.Lock()
_bucket_ready = False


def _ensure_public_bucket() -> None:
    global _bucket_ready
    if _bucket_ready:
        return

    with _bucket_lock:
        if _bucket_ready:
            return
        storage = get_service_supabase().storage
        try:
            storage.get_bucket(BUCKET_NAME)
        except Exception:
            try:
                storage.create_bucket(BUCKET_NAME, options={"public": True})
            except Exception as create_error:
                # Another worker may have created the bucket after get_bucket.
                try:
                    storage.get_bucket(BUCKET_NAME)
                except Exception:
                    raise create_error
        _bucket_ready = True
        logger.info("[media.storage] Storage-Bucket %s erreichbar", BUCKET_NAME)


def _compact_image(data: bytes) -> tuple[bytes, str | None, str | None]:
    """Return WebP bytes when smaller, preserving animation and transparency."""
    with Image.open(io.BytesIO(data)) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        save_options: dict = {"format": "WEBP", "quality": WEBP_QUALITY, "method": 6}

        if getattr(source, "is_animated", False):
            frames = []
            durations = []
            for frame in ImageSequence.Iterator(source):
                converted = ImageOps.exif_transpose(frame.copy())
                converted.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION), Image.Resampling.LANCZOS)
                frames.append(converted.convert("RGBA" if "A" in converted.getbands() else "RGB"))
                durations.append(frame.info.get("duration", source.info.get("duration", 100)))
            if frames:
                save_options.update(
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=source.info.get("loop", 0),
                )
                frames[0].save(output, **save_options)
            else:
                image.save(output, **save_options)
        else:
            image.save(output, **save_options)

    compressed = output.getvalue()
    if not compressed or len(compressed) >= len(data):
        return data, None, None
    return compressed, "image/webp", "webp"


async def store_discord_image(
    attachment,
    *,
    guild_id: int | str,
    channel_id: int | str,
    message_id: int | str,
) -> str:
    """Upload a compressed Discord image and return its stable public URL."""
    raw_data = await attachment.read()
    try:
        compacted, content_type, extension = await asyncio.to_thread(_compact_image, raw_data)
    except Exception:
        logger.exception("Image %s could not be compressed; storing original bytes", attachment.filename)
        compacted = raw_data
        content_type = attachment.content_type or "application/octet-stream"
        extension = PurePosixPath(attachment.filename).suffix.lstrip(".") or "bin"
    else:
        if content_type is None or extension is None:
            compacted = raw_data
            content_type = attachment.content_type or "application/octet-stream"
            extension = PurePosixPath(attachment.filename).suffix.lstrip(".") or "bin"

    object_path = (
        f"{guild_id}/{channel_id}/{message_id}/"
        f"{attachment.id}.{extension}"
    )

    def upload_and_get_url() -> str:
        _ensure_public_bucket()
        bucket = get_service_supabase().storage.from_(BUCKET_NAME)
        bucket.upload(
            object_path,
            compacted,
            file_options={"content-type": content_type, "upsert": "true"},
        )
        return bucket.get_public_url(object_path)

    url = await asyncio.to_thread(upload_and_get_url)
    logger.info(
        "[media.storage] Bild gespeichert: %s/%s (%s -> %s Bytes)",
        BUCKET_NAME, object_path, len(raw_data), len(compacted),
    )
    return url
