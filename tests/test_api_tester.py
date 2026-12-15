from types import SimpleNamespace

import pytest

from bot.tools.api_tester_gui import (
    ApiTesterApp, _parse_json_body, _resolve_path_placeholders, _safe_history_url,
)


def var(value):
    return SimpleNamespace(get=lambda: value)


def test_ticket_path_and_query():
    tester = SimpleNamespace(
        base_url_var=var("https://example.test/"),
        url_var=var("/open-api/tickets/{kanal}/ablehnen"),
        _path_vars={"kanal": var("123456789012345678")},
        auth_var=var("header"), key_var=var("secret"),
        _collect_params=lambda: {"guild_id": "42"},
    )
    assert ApiTesterApp._build_full_url(tester) == (
        "https://example.test/open-api/tickets/123456789012345678/ablehnen?guild_id=42"
    )
    with pytest.raises(ValueError, match="kanal"):
        _resolve_path_placeholders("/open-api/tickets/{kanal}", {})
    assert _resolve_path_placeholders("/{name}", {"name": "a/b"}) == "/a%2Fb"


def test_json_and_history():
    assert _parse_json_body("POST", '{"bearbeiter":"Milo","grund":"Test"}') == {
        "bearbeiter": "Milo", "grund": "Test"
    }
    assert _parse_json_body("GET", "invalid") is None
    with pytest.raises(ValueError, match="Ungültiges JSON"):
        _parse_json_body("POST", "{")
    assert _safe_history_url("https://example.test/open-api/tickets/22?api_key=insel_secret&guild_id=11") == (
        "https://example.test/open-api/tickets/22?guild_id=11"
    )


def test_request_sends_utf8_json(monkeypatch):
    from bot.tools import api_tester_gui as tester_module

    calls = []
    response = object()
    monkeypatch.setattr(tester_module.requests, "request", lambda **kwargs: calls.append(kwargs) or response)
    callbacks = []
    tester = SimpleNamespace(after=lambda *args: callbacks.append(args), _on_response=lambda *_: None)
    ApiTesterApp._do_request(tester, "POST", "https://example.test/open-api/tickets/22/ablehnen",
                             {"Content-Type": "application/json"}, '{"grund":"Prüfung"}')
    assert calls[0]["data"].decode("utf-8") == '{"grund":"Prüfung"}'
    assert calls[0]["timeout"] == 100
    assert callbacks[0][2] is response
