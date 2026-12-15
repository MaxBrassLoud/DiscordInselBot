import asyncio
import logging
import threading
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from flask import Flask


@pytest.fixture
def api(monkeypatch):
    from bot.core.web_app.flask_app import open_api_routes as routes
    from bot.core.web_app.flask_app import ticket_api_routes as tickets

    row = {"server_id": "11", "app_id": 7, "channel_id": "22", "creator_id": "33",
           "minecraft_name": "Steve", "status": "open", "claimed_by": None,
           "updated_at": "2026-01-01T00:00:00+00:00"}
    query = MagicMock()
    query.select.return_value = query
    query.eq.return_value = query
    query.limit.return_value = query
    query.execute.side_effect = lambda: SimpleNamespace(data=[dict(row)])
    db = MagicMock()
    db.table.return_value = query
    keys = {
        routes._hash_key("insel_read"): {"id": 1, "guild_id": "11", "scopes": "tickets.read,users.read"},
        routes._hash_key("insel_write"): {"id": 2, "guild_id": "11", "scopes": "tickets.read,tickets.write"},
        routes._hash_key("insel_global"): {"id": 3, "scopes": "tickets.read"},
        routes._hash_key("insel_expired"): {"id": 4, "scopes": "tickets.read", "expires_at": "2000-01-01"},
    }
    monkeypatch.setattr(routes, "_load_api_key", keys.get)
    monkeypatch.setattr(routes, "_update_last_used", lambda _: None)
    state = SimpleNamespace(bot=None)
    monkeypatch.setattr(routes, "_get_bot", lambda: state.bot)
    monkeypatch.setattr(tickets, "get_service_supabase", lambda: db)
    routes._rate_buckets.clear()
    app = Flask(__name__)
    routes.register_open_api_routes(app)
    yield SimpleNamespace(client=app.test_client(), row=row, routes=routes, tickets=tickets, keys=keys, db=db, state=state)
    routes._rate_buckets.clear()


def headers(key="insel_write"):
    return {"Authorization": f"Bearer {key}"}


def test_status_auth_scope_server_and_closed_history(api):
    path = "/open-api/tickets/22"
    assert api.client.get(path).status_code == 401
    assert api.client.get(path, headers=headers("insel_expired")).status_code == 401
    assert api.client.post(path + "/annehmen", headers=headers("insel_read"),
                           json={"bearbeiter": "Milo"}).status_code == 403
    assert api.client.get(path + "?guild_id=99", headers=headers()).status_code == 403
    assert api.client.get(path, headers=headers("insel_global")).status_code == 400
    assert api.client.get(path + "?guild_id=11", headers=headers("insel_global")).status_code == 200
    api.row.update(status="accepted", closed_by="api:Milo", channel_closed_at="2026-01-02T00:00:00Z",
                   channel_closed_by="api:Alex")
    response = api.client.get(path, headers={"X-API-Key": "insel_read"})
    assert response.json == {"ok": True, "status": "geschlossen", "bearbeiter": "Alex",
                             "bewerber_id": "33", "minecraft_name": "Steve", "geaendert": 1767225600}
    assert api.client.post(path + "/schliessen", headers=headers(), json={"bearbeiter": "Milo"}).status_code == 409
    api.row["server_id"] = "99"
    assert api.client.get(path, headers=headers()).status_code == 403


@pytest.mark.parametrize("body", [None, [], {}, {"bearbeiter": ""}, {"bearbeiter": "Milo", "rollen": []},
                                  {"bearbeiter": "Milo", "grund": " "}, {"bearbeiter": "Milo", "grund": 1}])
def test_reject_requires_valid_body(api, body):
    response = api.client.post("/open-api/tickets/22/ablehnen", headers=headers(), json=body)
    assert response.status_code == 400
    assert response.json["ok"] is False


def test_rate_limit_and_endpoint_listing(api):
    api.keys[api.routes._hash_key("insel_read")]["rate_limit"] = 1
    assert api.client.get("/open-api/tickets/22", headers=headers("insel_read")).status_code == 200
    assert api.client.get("/open-api/tickets/22", headers=headers("insel_read")).status_code == 429
    listing = api.client.get("/open-api/endpoints", headers=headers("insel_read"))
    assert listing.status_code == 429
    key = api.keys[api.routes._hash_key("insel_write")]
    key["scopes"] += ",users.read"
    listing = api.client.get("/open-api/endpoints", headers=headers()).json["endpoints"]
    assert len([item for item in listing if item["id"].startswith("tickets.")]) == 5


def test_endpoint_listing_accepts_ticket_only_key(api):
    api.keys[api.routes._hash_key("insel_read")]["scopes"] = "tickets.read"
    response = api.client.get("/open-api/endpoints", headers=headers("insel_read"))
    assert response.status_code == 200
    assert any(item["id"] == "tickets.ablehnen" for item in response.json["endpoints"])


def test_post_dispatch_and_audit(api, monkeypatch, caplog):
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever)
    thread.start()
    bot = SimpleNamespace(loop=loop, is_ready=lambda: True, get_guild=lambda _: None)
    monkeypatch.setattr(api.tickets, "log", logging.getLogger("test.ticket.audit"))
    api.state.bot = bot

    async def dispatch(_bot, _row, action, name, reason):
        assert (action, name, reason) == ("uebernehmen", "Milo", None)
        api.row["claimed_by"] = "api:Milo"
        return api.row

    monkeypatch.setattr(api.tickets, "_run_action", dispatch)
    try:
        with caplog.at_level(logging.INFO, logger="test.ticket.audit"):
            response = api.client.post("/open-api/tickets/22/uebernehmen?api_key=insel_write",
                                       json={"bearbeiter": "Milo"})
        assert response.json == {"ok": True, "status": "uebernommen", "bearbeiter": "Milo"}
        assert '"ticket": "22"' in caplog.text
        assert "insel_write" not in caplog.text
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join()
        loop.close()


def test_concurrent_claim_and_human_override(monkeypatch):
    from bot.features.applications import actions

    row = {"server_id": "11", "app_id": 7, "channel_id": "22", "creator_id": "33", "status": "open"}
    guild = SimpleNamespace(id=11)
    channel = SimpleNamespace(id=22, guild=guild, send=AsyncMock())
    monkeypatch.setattr(actions, "load_application", lambda *_: dict(row))
    monkeypatch.setattr(actions, "update_application", lambda _s, _a, fields: row.update(fields))

    async def scenario():
        async def claim(actor):
            return await actions.perform_action(action="uebernehmen", app=row, guild=guild,
                                                channel=channel, actor=actor, cfg={}, bot=None)
        results = await asyncio.gather(claim(actions.ApiActor("Milo")), claim(actions.ApiActor("Alex")),
                                       return_exceptions=True)
        assert sum(isinstance(result, actions.TicketActionError) for result in results) == 1
        assert channel.send.await_count == 1
        await claim(SimpleNamespace(id=44, mention="<@44>"))
        assert row["claimed_by"] == "44"
        assert channel.send.await_count == 2
        with pytest.raises(actions.TicketActionError):
            await claim(actions.ApiActor("Milo"))

    asyncio.run(scenario())


def test_accept_and_reject_cannot_repeat(monkeypatch):
    from bot.features.applications import actions

    row = {"server_id": "11", "app_id": 7, "channel_id": "22", "status": "open"}
    guild = SimpleNamespace(id=11)
    channel = SimpleNamespace(id=22, guild=guild)

    async def accept(*_):
        row.update(status="accepted", closed_by="api:Milo")

    accept_mock = AsyncMock(side_effect=accept)
    monkeypatch.setattr(actions, "load_application", lambda *_: dict(row))
    monkeypatch.setattr(actions.ApplicationManager, "accept_application", accept_mock)

    async def scenario():
        args = dict(app=row, guild=guild, channel=channel, actor=actions.ApiActor("Milo"), cfg={}, bot=None)
        await actions.perform_action(action="annehmen", **args)
        for action in ("annehmen", "ablehnen", "uebernehmen"):
            with pytest.raises(actions.TicketActionError):
                await actions.perform_action(action=action, reason="Grund", **args)
        assert accept_mock.await_count == 1

    asyncio.run(scenario())


def test_transcript_saved_before_delete_and_failure_blocks_deletion(monkeypatch):
    from bot.features.applications import manager

    app = {"server_id": "11", "app_id": 7, "status": "accepted"}
    message = SimpleNamespace(content="<script>", attachments=[], embeds=[],
                              author=SimpleNamespace(display_name="User"),
                              created_at=datetime.now(timezone.utc))

    async def history(**_):
        yield message

    channel = SimpleNamespace(id=22, history=history, send=AsyncMock(), delete=AsyncMock())
    db = MagicMock()
    monkeypatch.setattr(manager, "get_supabase", lambda: db)
    monkeypatch.setattr(manager, "update_application", MagicMock())
    actor = SimpleNamespace(display_name="Milo", mention="@Milo", id="api:Milo")
    asyncio.run(manager.ApplicationManager.close_application_channel(None, channel, app, actor))
    saved = db.table.return_value.upsert.call_args.args[0]
    assert "&lt;script&gt;" in saved["html"]
    channel.delete.assert_awaited_once()

    channel.delete.reset_mock()
    db.table.return_value.upsert.return_value.execute.side_effect = RuntimeError("DB down")
    with pytest.raises(RuntimeError):
        asyncio.run(manager.ApplicationManager.close_application_channel(None, channel, app, actor))
    channel.delete.assert_not_awaited()


def test_rejection_uses_configured_cooldown_and_saves_before_deleting(monkeypatch):
    from bot.features.applications import manager
    from bot.features.applications.actions import ApiActor

    events = []
    applicant = SimpleNamespace(send=AsyncMock())
    log_channel = SimpleNamespace(send=AsyncMock())
    guild = SimpleNamespace(id=11, name="Insel", get_member=lambda _: applicant,
                            get_channel=lambda _: log_channel)
    channel = SimpleNamespace(id=22, delete=AsyncMock(side_effect=lambda **_: events.append("delete")))
    app = {"server_id": "11", "app_id": 7, "creator_id": "33", "minecraft_name": "Steve"}

    async def save(*_):
        events.append("transcript")
        return b"<html>log</html>"

    monkeypatch.setattr(manager, "save_application_transcript", save)
    monkeypatch.setattr(manager, "get_supabase", lambda: MagicMock())
    monkeypatch.setattr(manager, "update_application", lambda _s, _a, fields: events.append(fields))
    asyncio.run(manager.ApplicationManager.reject_application(
        guild, channel, app, ApiActor("Milo"), "Grund", {"rejection_cooldown_hours": 168, "log_channel_id": "55"}
    ))
    assert events[0] == "transcript"
    assert events[1]["status"] == "rejected"
    assert events[-1] == "delete"
    assert "Wartezeit" in applicant.send.await_args.kwargs["embed"].description
    log_channel.send.assert_awaited_once()


def test_action_rejects_non_application_channels(monkeypatch):
    from bot.core.web_app.flask_app import ticket_api_routes as tickets

    guild = SimpleNamespace(id=11, get_channel=lambda _: SimpleNamespace(id=22))
    bot = SimpleNamespace(get_guild=lambda _: guild)
    with pytest.raises(RuntimeError, match="Bewerbungskanal"):
        asyncio.run(tickets._run_action(bot, {"server_id": "11", "channel_id": "22"},
                                        "schliessen", "Milo", None))


def test_access_log_redacts_query_and_key():
    from bot.core.web_app.flask_app.ticket_api_routes import _RedactOpenApiAccessLog

    record = logging.LogRecord("werkzeug", logging.INFO, "", 0, '%s',
                               ('GET /open-api/tickets/22?api_key=insel_secret HTTP/1.1',), None)
    assert _RedactOpenApiAccessLog().filter(record)
    assert "insel_secret" not in record.getMessage()
    assert "/open-api/tickets/22" in record.getMessage()


def test_close_retry_does_not_repeat_notice(monkeypatch):
    from bot.features.applications import manager
    from bot.features.applications.actions import ApiActor

    app = {"server_id": "11", "app_id": 7, "status": "accepted"}
    channel = SimpleNamespace(send=AsyncMock(), delete=AsyncMock(side_effect=[RuntimeError("offline"), None]))
    monkeypatch.setattr(manager, "save_application_transcript", AsyncMock(return_value=b"log"))
    monkeypatch.setattr(manager, "update_application", lambda _s, _a, fields: app.update(fields))

    async def scenario():
        with pytest.raises(RuntimeError):
            await manager.ApplicationManager.close_application_channel(None, channel, dict(app), ApiActor("Milo"))
        assert app["channel_closed_at"] is None
        await manager.ApplicationManager.close_application_channel(None, channel, dict(app), ApiActor("Milo"))
        assert app["channel_closed_at"]

    asyncio.run(scenario())
    channel.send.assert_awaited_once()
