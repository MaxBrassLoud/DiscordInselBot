import unittest
from unittest.mock import patch
from bot.features.moderation.link_protection import (
    URL_PATTERN,
    _extract_twitch_channel,
    _extract_youtube_channel,
    _is_allowed_url,
    _normalise_url,
    _exact_url,
    _set_link_config,
    _allow_exact_link,
)


class LinkProtectionUrlTests(unittest.TestCase):
    def test_normalises_case_idn_and_trailing_punctuation(self):
        self.assertEqual(_normalise_url("HTTPS://B\u00dcCHER.example./shop/!"), ("xn--bcher-kva.example", "/shop"))

    def test_rejects_non_web_and_malformed_urls(self):
        self.assertEqual(_normalise_url("javascript:alert(1)"), ("", ""))
        self.assertEqual(_normalise_url("https://example.com:99999"), ("", ""))

    def test_detects_bare_domains_but_not_email_addresses(self):
        content = "Besuche example.com/path und https://www.example.org. mail@example.net bleibt Text."
        self.assertEqual(URL_PATTERN.findall(content), ["example.com/path", "https://www.example.org."])

    def test_whitelist_respects_domain_boundaries_and_paths(self):
        allowed = [{"url": "example.com/safe", "channel_id": None, "user_id": None}]
        self.assertTrue(_is_allowed_url("https://cdn.example.com/safe/file", allowed, "1", "2"))
        self.assertFalse(_is_allowed_url("https://evil-example.com/safe", allowed, "1", "2"))
        self.assertFalse(_is_allowed_url("https://example.com/unsafe", allowed, "1", "2"))

    def test_exact_urls_preserve_query_and_fragment(self):
        self.assertEqual(_exact_url("https://EXAMPLE.com/watch?v=abc#t"), "https://example.com/watch?v=abc#t")
        self.assertNotEqual(_exact_url("https://example.com/watch?v=abc"), _exact_url("https://example.com/watch?v=other"))

    def test_rejects_credentials_ports_and_traversal(self):
        for url in ("https://example.com@evil.test/", "https://example.com:444/", "https://example.com/safe/%2e%2e/private"):
            self.assertEqual(_normalise_url(url), ("", ""))

    def test_platform_content_is_not_mistaken_for_channel(self):
        self.assertIsNone(_extract_youtube_channel("https://youtube.com/watch?v=OpenAI"))
        self.assertIsNone(_extract_twitch_channel("https://clips.twitch.tv/OpenAI"))
        self.assertIsNone(_extract_twitch_channel("https://twitch.tv/videos/123"))
        self.assertIsNone(_extract_twitch_channel("https://evil.test/twitch.tv/OpenAI"))

    def test_bare_unicode_and_query_links(self):
        self.assertEqual(URL_PATTERN.findall("bücher.example/a?q=1 und mail@example.net"), ["bücher.example/a?q=1"])
        self.assertEqual(URL_PATTERN.findall("discord.gg/example"), ["discord.gg/example"])

    def test_scoped_domain_rules(self):
        rules = [{"url": "example.com", "channel_id": "10", "user_id": "20"}]
        self.assertTrue(_is_allowed_url("https://sub.example.com/a", rules, "10", "20"))
        self.assertFalse(_is_allowed_url("https://example.com/a", rules, "11", "20"))
        self.assertFalse(_is_allowed_url("https://example.com/a", rules, "10", "21"))

    def test_config_insert_includes_guild_id(self):
        with patch("bot.features.moderation.link_protection.get_supabase") as client:
            _set_link_config("123", {"enabled": True})
            client.return_value.table.return_value.upsert.assert_called_once_with(
                {"enabled": True, "server_id": "123"}, on_conflict="server_id"
            )

    def test_exact_grant_keeps_member_and_query(self):
        with patch("bot.features.moderation.link_protection.get_supabase") as client:
            _allow_exact_link("123", "456", "https://example.com/a?v=1", "789")
            client.return_value.table.return_value.upsert.assert_called_once_with(
                {"server_id": "123", "user_id": "456", "url": "https://example.com/a?v=1", "created_by": "789"},
                on_conflict="server_id,user_id,url",
            )

    def test_platform_matches_require_the_real_platform_host(self):
        self.assertEqual(_extract_youtube_channel("https://youtube.com/@OpenAI"), "openai")
        self.assertIsNone(_extract_youtube_channel("https://evil.test/youtube.com/@OpenAI"))
        self.assertEqual(_extract_twitch_channel("https://twitch.tv/OpenAI"), "openai")
        self.assertIsNone(_extract_twitch_channel("https://evil.test/twitch.tv/OpenAI"))


if __name__ == "__main__":
    unittest.main()
