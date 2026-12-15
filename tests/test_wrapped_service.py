from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from bot.features.wrapped.service import (
    build_year_summary,
    message_metadata,
    split_interval_by_local_day,
)


def test_message_metadata_keeps_only_derived_counts():
    metrics = message_metadata(
        "Hello Insel! https://example.com and www.insel.test",
        attachments=2, embeds=1, stickers=3,
    )
    assert metrics == {
        "messages": 1, "message_characters": 51, "message_words": 3,
        "attachments": 2, "embeds": 1, "stickers": 3, "links": 2,
    }


def test_voice_interval_uses_local_day_boundary():
    chunks = split_interval_by_local_day(
        datetime(2027, 1, 1, 22, 55, tzinfo=timezone.utc),
        datetime(2027, 1, 1, 23, 10, tzinfo=timezone.utc),
        ZoneInfo("Europe/Berlin"),
    )
    assert chunks == [("2027-01-01", 300), ("2027-01-02", 600)]


def test_voice_interval_handles_summer_time_change():
    chunks = split_interval_by_local_day(
        datetime(2027, 3, 27, 23, tzinfo=timezone.utc),
        datetime(2027, 3, 28, 22, tzinfo=timezone.utc),
        ZoneInfo("Europe/Berlin"),
    )
    assert chunks == [("2027-03-28", 23 * 3600)]


def test_year_summary_uses_only_daily_totals():
    summary = build_year_summary(2027, [
        {"activity_date": "2027-01-01", "messages": 8, "message_words": 20,
         "attachments": 2, "reactions_given": 5, "commands_used": 2, "voice_seconds": 5400},
        {"activity_date": "2027-01-02", "messages": 3, "commands_used": 4},
    ])
    assert summary.active_days == 2
    assert summary.messages == 11
    assert summary.commands_used == 6
    assert summary.voice_seconds == 5400
    assert not hasattr(summary, "favourite_command")
    assert not hasattr(summary, "favourite_channel_id")
    assert not hasattr(summary, "peak_hour")
