"""Retry only temporary OS resource errors during stream account updates."""

import errno
from unittest.mock import MagicMock, patch

from bot.features.stream_notifications import manager


def test_update_retries_temporary_resource_error():
    client = MagicMock()
    execute = client.table.return_value.update.return_value.eq.return_value.execute
    wrapped = RuntimeError("HTTP request failed")
    wrapped.__cause__ = OSError(errno.EAGAIN, "Resource temporarily unavailable")
    execute.side_effect = [wrapped, None]
    with (
        patch.object(manager, "get_supabase", return_value=client),
        patch.object(manager.time, "sleep") as sleep,
    ):
        assert manager.StreamAccountManager.update_account(13, {"last_error": None})
    assert execute.call_count == 2
    sleep.assert_called_once()


def test_update_stops_after_bounded_retries():
    client = MagicMock()
    execute = client.table.return_value.update.return_value.eq.return_value.execute
    execute.side_effect = OSError(errno.EAGAIN, "Resource temporarily unavailable")
    with (
        patch.object(manager, "get_supabase", return_value=client),
        patch.object(manager.time, "sleep") as sleep,
    ):
        assert not manager.StreamAccountManager.update_account(13, {"last_error": None})
    assert execute.call_count == manager.UPDATE_ATTEMPTS
    assert sleep.call_count == manager.UPDATE_ATTEMPTS - 1


def test_update_does_not_retry_other_errors():
    client = MagicMock()
    execute = client.table.return_value.update.return_value.eq.return_value.execute
    execute.side_effect = ValueError("Invalid query")
    with (
        patch.object(manager, "get_supabase", return_value=client),
        patch.object(manager.time, "sleep") as sleep,
    ):
        assert not manager.StreamAccountManager.update_account(13, {"last_error": None})
    assert execute.call_count == 1
    sleep.assert_not_called()
