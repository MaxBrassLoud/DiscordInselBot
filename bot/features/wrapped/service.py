"""Pure helpers for privacy-preserving Insel Wrapped aggregations."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Iterable, Mapping
from zoneinfo import ZoneInfo


_LINK_RE = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>]+")
_WORD_RE = re.compile(r"\b[^\W_]+(?:['’-][^\W_]+)*\b", re.UNICODE)


def message_metadata(
    content: str | None,
    *,
    attachments: int = 0,
    embeds: int = 0,
    stickers: int = 0,
) -> dict[str, int]:
    """Return derived counters only; the original message text is never retained."""
    content = content or ""
    links = _LINK_RE.findall(content)
    text_without_links = _LINK_RE.sub("", content)
    return {
        "messages": 1,
        "message_characters": len(content),
        "message_words": len(_WORD_RE.findall(text_without_links)),
        "attachments": max(0, attachments),
        "embeds": max(0, embeds),
        "stickers": max(0, stickers),
        "links": len(links),
    }


def command_path(data: Mapping[str, object] | None) -> str | None:
    """Get an interaction's slash-command path without reading its values."""
    if not data or not isinstance(data.get("name"), str):
        return None
    parts = [data["name"]]
    options = data.get("options")
    while isinstance(options, list) and options:
        option = next((item for item in options if isinstance(item, Mapping)), None)
        if not option:
            break
        if option.get("type") not in (1, 2) or not isinstance(option.get("name"), str):
            break
        parts.append(option["name"])
        options = option.get("options")
    return " ".join(parts)


def split_interval_by_local_hour(
    start: datetime,
    end: datetime,
    tz: ZoneInfo,
) -> list[tuple[str, int, int]]:
    """Split a UTC interval into local (date, hour, seconds) portions.

    Five-minute checkpoints keep this small and preserve a user's local day
    boundary for yearly summaries. Zero/negative intervals produce no rows.
    """
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    start = start.astimezone(timezone.utc)
    end = end.astimezone(timezone.utc)
    if end <= start:
        return []

    chunks: list[tuple[str, int, int]] = []
    cursor = start
    while cursor < end:
        local_cursor = cursor.astimezone(tz)
        next_local_hour = (local_cursor.replace(minute=0, second=0, microsecond=0)
                           + timedelta(hours=1))
        boundary = next_local_hour.astimezone(timezone.utc)
        # Defensive fallback for unusual DST transitions.
        if boundary <= cursor:
            boundary = cursor + timedelta(minutes=1)
        portion_end = min(end, boundary)
        seconds = max(0, round((portion_end - cursor).total_seconds()))
        if seconds:
            chunks.append((local_cursor.date().isoformat(), local_cursor.hour, seconds))
        cursor = portion_end
    return chunks


def _total(rows: Iterable[Mapping[str, object]], key: str) -> int:
    return sum(int(row.get(key) or 0) for row in rows)


@dataclass(frozen=True)
class YearSummary:
    year: int
    active_days: int
    messages: int
    message_characters: int
    message_words: int
    attachments: int
    embeds: int
    stickers: int
    links: int
    reactions_given: int
    reactions_received: int
    commands_used: int
    voice_seconds: int
    stream_seconds: int
    video_seconds: int
    favourite_channel_id: str | None
    peak_hour: int | None
    favourite_command: str | None


def build_year_summary(
    year: int,
    daily_rows: Iterable[Mapping[str, object]],
    channel_rows: Iterable[Mapping[str, object]],
    hourly_rows: Iterable[Mapping[str, object]],
    command_rows: Iterable[Mapping[str, object]],
) -> YearSummary:
    """Build a user recap from already aggregated database rows."""
    daily = list(daily_rows)
    channels = list(channel_rows)
    hourly = list(hourly_rows)
    commands = list(command_rows)

    channel_scores: Counter[str] = Counter()
    for row in channels:
        channel_id = row.get("channel_id")
        if channel_id:
            # Voice time is weighted in minutes so a short text message does
            # not outweigh an actual evening spent in a voice channel.
            channel_scores[str(channel_id)] += (
                int(row.get("messages") or 0)
                + int(row.get("voice_seconds") or 0) // 60
            )

    hour_scores: Counter[int] = Counter()
    for row in hourly:
        hour_scores[int(row.get("hour") or 0)] += (
            int(row.get("messages") or 0)
            + int(row.get("reactions_given") or 0)
            + int(row.get("commands_used") or 0)
            + int(row.get("voice_seconds") or 0) // 60
        )

    command_scores: Counter[str] = Counter()
    for row in commands:
        name = row.get("command_name")
        if name:
            command_scores[str(name)] += int(row.get("uses") or 0)

    return YearSummary(
        year=year,
        active_days=len({str(row.get("activity_date")) for row in daily}),
        messages=_total(daily, "messages"),
        message_characters=_total(daily, "message_characters"),
        message_words=_total(daily, "message_words"),
        attachments=_total(daily, "attachments"),
        embeds=_total(daily, "embeds"),
        stickers=_total(daily, "stickers"),
        links=_total(daily, "links"),
        reactions_given=_total(daily, "reactions_given"),
        reactions_received=_total(daily, "reactions_received"),
        commands_used=_total(daily, "commands_used"),
        voice_seconds=_total(daily, "voice_seconds"),
        stream_seconds=_total(daily, "stream_seconds"),
        video_seconds=_total(daily, "video_seconds"),
        favourite_channel_id=channel_scores.most_common(1)[0][0] if channel_scores else None,
        peak_hour=hour_scores.most_common(1)[0][0] if hour_scores else None,
        favourite_command=command_scores.most_common(1)[0][0] if command_scores else None,
    )
