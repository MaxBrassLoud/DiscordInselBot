"""Helpers for the daily, content-free Insel Wrapped counters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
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
    return {
        "messages": 1,
        "message_characters": len(content),
        "message_words": len(_WORD_RE.findall(_LINK_RE.sub("", content))),
        "attachments": max(0, attachments),
        "embeds": max(0, embeds),
        "stickers": max(0, stickers),
        "links": len(links),
    }


def split_interval_by_local_day(
    start: datetime, end: datetime, tz: ZoneInfo,
) -> list[tuple[str, int]]:
    """Split elapsed time at local midnights, including DST changes."""
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    cursor = start.astimezone(timezone.utc)
    end = end.astimezone(timezone.utc)
    chunks: list[tuple[str, int]] = []
    while cursor < end:
        day = cursor.astimezone(tz).date()
        boundary = datetime.combine(day + timedelta(days=1), time.min, tz).astimezone(timezone.utc)
        if boundary <= cursor:
            boundary = cursor + timedelta(minutes=1)
        portion_end = min(end, boundary)
        seconds = max(0, round((portion_end - cursor).total_seconds()))
        if seconds:
            chunks.append((day.isoformat(), seconds))
        cursor = portion_end
    return chunks


@dataclass(frozen=True)
class DayActivity:
    activity_date: str
    messages: int
    voice_seconds: int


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
    daily_activity: tuple[DayActivity, ...]


def build_year_summary(year: int, daily_rows: Iterable[Mapping[str, object]]) -> YearSummary:
    """Build a recap from daily totals without channel or command details."""
    daily = list(daily_rows)

    def total(key: str) -> int:
        return sum(int(row.get(key) or 0) for row in daily)

    return YearSummary(
        year=year,
        active_days=len({str(row["activity_date"]) for row in daily if row.get("activity_date")}),
        messages=total("messages"),
        message_characters=total("message_characters"),
        message_words=total("message_words"),
        attachments=total("attachments"),
        embeds=total("embeds"),
        stickers=total("stickers"),
        links=total("links"),
        reactions_given=total("reactions_given"),
        reactions_received=total("reactions_received"),
        commands_used=total("commands_used"),
        voice_seconds=total("voice_seconds"),
        stream_seconds=total("stream_seconds"),
        video_seconds=total("video_seconds"),
        daily_activity=tuple(
            DayActivity(
                activity_date=str(row["activity_date"]),
                messages=int(row.get("messages") or 0),
                voice_seconds=int(row.get("voice_seconds") or 0),
            )
            for row in sorted(daily, key=lambda item: str(item.get("activity_date") or ""))
            if row.get("activity_date")
        ),
    )
