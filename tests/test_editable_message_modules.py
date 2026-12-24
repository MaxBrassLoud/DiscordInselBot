import asyncio
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from flask import Flask

from bot.features.editable_messages.content import build_message, build_segment
from bot.features.editable_messages.cog import _build_embed, _embed_data_from_message, message_payload
from bot.features.editable_messages.content import render_text
from bot.core.web_app.flask_app import editable_message_routes as routes


def modules():
    return [
        {"type": "text", "name": "Info", "value": "Baustelle", "inline": True},
        {"type": "coordinates", "name": "Farm", "x": "-120", "y": "64", "z": "300", "dimension": "Nether"},
        {"type": "progress", "name": "Steine", "current": "32", "target": "64", "unit": "Blöcke"},
        {"type": "checklist", "name": "Aufgaben", "items_text": "Lager bauen\n✅ Fundament\n⬜ Dach"},
    ]


def test_modules_round_trip_through_discord_editor():
    data = build_message({"color": 0}, modules())
    assert data["segments"][1]["value"] == "📍 X: **-120** · Y: **64** · Z: **300**\n🌍 **Dimension:** Nether"
    assert data["segments"][2]["value"] == "`█████░░░░░` **50%**\n32 / 64 Blöcke"
    assert data["segments"][3]["value"] == "⬜ Lager bauen\n✅ Fundament\n⬜ Dach"
    embed = _build_embed(data, 7)
    assert len(embed.fields) == 4 and embed.fields[0].inline
    stored = _embed_data_from_message(SimpleNamespace(embeds=[embed]), data)
    assert build_message(stored, stored["segments"], 7) == data


@pytest.mark.parametrize("segment", [
    {"type": "progress", "name": "X", "current": "1", "target": "0"},
    {"type": "progress", "name": "X", "current": "-1", "target": "2"},
    {"type": "progress", "name": "X", "current": "1.5", "target": "2"},
    {"type": "coordinates", "name": "X", "x": "1", "y": "2", "z": "3"},
    {"type": "checklist", "name": "X", "items_text": "a\n" * 400},
    {"type": "text", "name": "X", "value": "a" * 1025},
    {"type": "unknown", "name": "X", "value": "a"},
])
def test_invalid_or_expanded_modules_are_rejected(segment):
    with pytest.raises(ValueError):
        build_segment(segment)


def test_embed_limit_counts_modules_and_footer():
    with pytest.raises(ValueError):
        build_message({}, [modules()[0]] * 26)
    with pytest.raises(ValueError):
        build_message({"description": "a" * 4000}, [{"name": "X", "value": "b" * 1000}] * 2)


@pytest.fixture
def client(monkeypatch):
    row = {"id": 7, "guild_id": "12345", "channel_id": "67890", "message_id": "999",
           "embed_data": build_message({"title": "Alt"}, modules(), 7)}
    class Store:
        def table(self, name):
            assert name == "editable_messages"
            return self
        def select(self, fields): return self
        def eq(self, field, value):
            assert str(row[field]) == str(value)
            return self
        def limit(self, value): return self
        def order(self, value): return self
        def execute(self): return SimpleNamespace(data=[row])
        def update(self, data):
            row.update(data)
            return self
        def insert(self, data):
            row.update(data)
            return self
    message = SimpleNamespace(id=999, author=SimpleNamespace(id=1))
    message.edit = AsyncMock(return_value=message)
    message.delete = AsyncMock()
    channel = MagicMock(spec=discord.TextChannel)
    channel.id = 67890
    channel.name = "projekte"
    channel.fetch_message = AsyncMock(return_value=message)
    channel.send = AsyncMock(return_value=message)
    guild = SimpleNamespace(get_channel=lambda id: channel, text_channels=[channel])
    bot = SimpleNamespace(is_ready=lambda: True, loop=SimpleNamespace(is_running=lambda: True),
                          get_guild=lambda id: guild, user=SimpleNamespace(id=1))
    def run(coro, loop):
        future = Future()
        try: future.set_result(asyncio.run(coro))
        except Exception as error: future.set_exception(error)
        return future
    monkeypatch.setattr(routes, "get_service_supabase", Store)
    monkeypatch.setattr(routes.asyncio, "run_coroutine_threadsafe", run)
    app = Flask(__name__)
    app.secret_key = "tests"
    routes.register_editable_message_routes(app, lambda f: f, lambda u: True,
                                           lambda: bot, lambda _: None, lambda _: None)
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["user"] = {"id": "1"}
        yield client, row, message, channel


def test_header_only_update_preserves_all_existing_modules(client):
    http, row, message, _ = client
    before = row["embed_data"]["segments"]
    response = http.post('/api/setup/editable-messages/12345', json={"id": 7, "channel_id": "67890", "title": "Neu"})
    assert response.status_code == 200
    assert row["embed_data"]["segments"] == before
    assert len(message.edit.call_args.kwargs["embed"].fields) == 4


def test_create_modules_only_then_load_reorder_and_remove(client):
    http, row, message, channel = client
    response = http.post('/api/setup/editable-messages/12345', json={"channel_id": "67890", "segments": modules()})
    assert response.status_code == 200
    assert len(channel.send.call_args.kwargs["embed"].fields) == 4
    loaded = http.get('/api/setup/editable-messages/12345').get_json()["messages"][0]
    segments = loaded["embed_data"]["segments"]
    reordered = [segments[3], segments[1], segments[0]]
    response = http.post('/api/setup/editable-messages/12345', json={"id": 7, "channel_id": "67890", "segments": reordered})
    assert response.status_code == 200
    assert row["embed_data"]["segments"] == reordered
    response = http.post('/api/setup/editable-messages/12345', json={"id": 7, "channel_id": "67890", "title": "Nur Text", "segments": []})
    assert response.status_code == 200
    assert not message.edit.call_args.kwargs["embed"].fields


def test_invalid_modules_do_not_modify_discord_or_storage(client):
    http, row, message, channel = client
    response = http.post('/api/setup/editable-messages/12345', json={"id": 7, "channel_id": "67890", "segments": [None]})
    assert response.status_code == 400
    message.edit.assert_not_called()
    channel.send.assert_not_called()
    assert len(row["embed_data"]["segments"]) == 4


def test_text_format_round_trip_and_switch(client):
    http, row, message, _ = client
    response = http.post('/api/setup/editable-messages/12345', json={
        "id": 7, "channel_id": "67890", "format": "text",
        "title": "Plan", "description": "Start",
        "segments": [{"type": "text", "name": "Ort", "value": "Spawn"}],
    })
    assert response.status_code == 200
    payload = message.edit.call_args.kwargs
    assert payload["content"] == "**Plan**\n\nStart\n\n**Ort**\nSpawn"
    assert payload["embed"] is None
    assert row["embed_data"]["format"] == "text"
    response = http.post('/api/setup/editable-messages/12345', json={
        "id": 7, "channel_id": "67890", "format": "embed",
        "title": "Plan", "description": "Start",
    })
    assert response.status_code == 200
    assert message.edit.call_args.kwargs["content"] is None
    assert message.edit.call_args.kwargs["embed"].title == "Plan"
    assert row["embed_data"]["segments"][0]["name"] == "Ort"


def test_text_limit_and_invalid_format():
    with pytest.raises(ValueError):
        build_message({"format": "text", "description": "a" * 2001}, [])
    with pytest.raises(ValueError):
        build_message({"format": "other", "title": "Test"}, [])
    data = build_message({"format": "text", "description": "a" * 2000}, [])
    assert len(render_text(data)) == 2000
    assert "embed" not in message_payload(data)
