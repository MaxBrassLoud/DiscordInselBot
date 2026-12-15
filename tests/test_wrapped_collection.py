import asyncio
import sys
from collections import defaultdict
from datetime import datetime, timezone

from bot.features.wrapped.presentation import WrappedPages, wrapped_page
from bot.features.wrapped.service import build_year_summary


def test_collector_batches_only_daily_totals(monkeypatch):
    supabase_client = sys.modules.get("bot.core.supabase_client")
    if supabase_client is not None and not hasattr(supabase_client, "get_service_supabase"):
        monkeypatch.setattr(supabase_client, "get_service_supabase", lambda: None, raising=False)
    from bot.features.wrapped.cog import GuildTrackingConfig, VoiceSession, WrappedCog

    cog = object.__new__(WrappedCog)
    cog._user_daily = defaultdict(dict)
    cog._guild_daily = defaultdict(dict)
    cog._privacy_deletions = set()
    cog._event_count = 0
    config = GuildTrackingConfig(True, "Europe/Berlin", 2)
    now = datetime(2027, 1, 1, 12, tzinfo=timezone.utc)
    cog._record_user_metrics("1", "2", now, config, {"commands_used": 2})
    cog._record_voice_interval(
        "1", "2", VoiceSession(now, True, False),
        datetime(2027, 1, 1, 12, 5, tzinfo=timezone.utc), config,
    )
    payload = cog._drain_pending()
    assert set(payload) == {"p_user_daily", "p_guild_daily"}
    assert payload["p_user_daily"][0] == {
        "server_id": "1", "user_id": "2", "activity_date": "2027-01-01",
        "commands_used": 2, "voice_seconds": 300, "stream_seconds": 300,
    }
    cog._restore_pending(payload)
    cog._privacy_deletions.add(("1", "2"))
    cog._record_user_metrics("1", "2", now, config, {"messages": 1})
    assert cog._user_daily[("1", "2", "2027-01-01")].get("messages", 0) == 0


def test_discord_presentation_has_three_pages():
    async def check():
        summary = build_year_summary(2027, [{"activity_date": "2027-01-01", "messages": 9}])
        view = WrappedPages(summary, 123, "Insel")
        assert view.previous.disabled
        assert not view.next_page.disabled
        assert all(wrapped_page(summary, "Insel", page).fields for page in range(3))
        view.stop()

    asyncio.run(check())
