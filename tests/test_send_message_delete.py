from unittest.mock import patch

import pytest

from bot.tools.send_message import delete_discord_message, parse_delete_target


def test_delete_target_ids_and_links():
    assert parse_delete_target("456", "123") == ("123", "456")
    assert parse_delete_target("https://discord.com/channels/111/123/456") == ("123", "456")
    assert parse_delete_target("https://canary.discord.com/channels/111/123/456") == ("123", "456")


@pytest.mark.parametrize("message,channel", [("", "123"), ("456", ""), ("0", "123"),
                                              ("https://example.com/channels/1/2/3", "123"),
                                              (str(2**64), "123")])
def test_invalid_delete_targets(message, channel):
    with pytest.raises(ValueError):
        parse_delete_target(message, channel)


def test_delete_uses_discord_endpoint():
    with patch("bot.tools.send_message.requests.delete") as delete:
        delete_discord_message("token", "123", "456")
    delete.assert_called_once_with(
        "https://discord.com/api/v10/channels/123/messages/456",
        headers={"Authorization": "Bot token"}, timeout=20,
    )
