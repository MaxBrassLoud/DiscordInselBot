from bot.core.settings import SETTINGS_INSERT_DEFAULTS, build_settings_insert


def test_settings_insert_is_valid_for_every_feature_first_run():
    payload = build_settings_insert("123", {"welcome_channel_id": "456"})

    assert payload["guild_id"] == "123"
    assert payload["welcome_channel_id"] == "456"
    for key, value in SETTINGS_INSERT_DEFAULTS.items():
        assert payload[key] == value


def test_settings_insert_does_not_replace_feature_values():
    payload = build_settings_insert("123", {"channel_id": "456", "delete_role_ids": "789"})

    assert payload["channel_id"] == "456"
    assert payload["delete_role_ids"] == "789"
