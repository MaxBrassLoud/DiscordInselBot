from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from bot.features.wrapped.service import (
    build_year_summary,
    command_path,
    message_metadata,
    split_interval_by_local_hour,
)


def test_message_metadata_keeps_only_derived_counts():
    metrics = message_metadata(
        "Hello Insel! https://example.com and www.insel.test",
        attachments=2,
        embeds=1,
        stickers=3,
    )

    assert metrics == {
        "messages": 1,
        "message_characters": 51,
        "message_words": 3,
        "attachments": 2,
        "embeds": 1,
        "stickers": 3,
        "links": 2,
    }
    assert "content" not in metrics


def test_command_path_omits_option_values_but_keeps_subcommand():
    data = {
        "name": "event",
        "options": [{"type": 1, "name": "erstellen", "options": [{"type": 3, "name": "titel", "value": "Privat"}]}],
    }

    assert command_path(data) == "event erstellen"


def test_voice_interval_uses_local_day_and_hour_boundary():
    berlin = ZoneInfo("Europe/Berlin")
    chunks = split_interval_by_local_hour(
        datetime(2027, 1, 1, 22, 55, tzinfo=timezone.utc),
        datetime(2027, 1, 1, 23, 10, tzinfo=timezone.utc),
        berlin,
    )

    assert chunks == [("2027-01-01", 23, 300), ("2027-01-02", 0, 600)]


def test_year_summary_uses_aggregates_for_wrapped_highlights():
    summary = build_year_summary(
        2027,
        [{
            "activity_date": "2027-01-01", "messages": 8,
            "message_characters": 120, "message_words": 20,
            "attachments": 2, "embeds": 1, "stickers": 0, "links": 3,
            "reactions_given": 5, "reactions_received": 4, "commands_used": 2,
            "voice_seconds": 5400, "stream_seconds": 300, "video_seconds": 0,
        }],
        [
            {"channel_id": "text", "messages": 8, "voice_seconds": 0},
            {"channel_id": "voice", "messages": 0, "voice_seconds": 5400},
        ],
        [
            {"hour": 20, "messages": 2, "reactions_given": 1, "commands_used": 0, "voice_seconds": 1800},
            {"hour": 21, "messages": 6, "reactions_given": 4, "commands_used": 2, "voice_seconds": 3600},
        ],
        [
            {"command_name": "event erstellen", "uses": 1},
            {"command_name": "level info", "uses": 4},
        ],
    )

    assert summary.active_days == 1
    assert summary.messages == 8
    assert summary.voice_seconds == 5400
    assert summary.favourite_channel_id == "voice"
    assert summary.peak_hour == 21
    assert summary.favourite_command == "level info"
