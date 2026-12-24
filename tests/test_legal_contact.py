import asyncio
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask

from bot.core.web_app.flask_app.contact_routes import register_contact_routes
from bot.core.web_app.flask_app.legal_routes import register_legal_routes


@pytest.fixture
def contact_app(monkeypatch):
    templates = Path(__file__).resolve().parents[1] / "bot/core/web_app/flask_app/templates"
    app = Flask(__name__, template_folder=str(templates))
    app.secret_key = "test-key"
    app.add_url_rule("/", "index", lambda: "Home")
    messages = []
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever)
    thread.start()

    class User:
        async def send(self, content, **kwargs):
            messages.append((content, kwargs))

    bot = SimpleNamespace(loop=loop, get_user=lambda _: User())
    register_legal_routes(app)
    register_contact_routes(app, lambda: bot, "12345")
    yield app.test_client(), messages, bot
    loop.call_soon_threadsafe(loop.stop)
    thread.join()
    loop.close()


def csrf(client):
    html = client.get("/kontakt").get_data(as_text=True)
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def test_legal_does_not_use_legacy_email(contact_app, monkeypatch):
    client, _, _ = contact_app
    monkeypatch.setenv("LEGAL_EMAIL", "old@example.org")
    monkeypatch.delenv("LEGAL_PUBLIC_EMAIL", raising=False)
    for path in ("/datenschutz", "/impressum"):
        page = client.get(path).get_data(as_text=True)
        assert "old@example.org" not in page
        assert 'href="/kontakt"' in page
    monkeypatch.setenv("LEGAL_PUBLIC_EMAIL", "kontakt@example.org")
    monkeypatch.setenv("LEGAL_OWNER_NAME", "Test Betreiber")
    monkeypatch.setenv("LEGAL_ADDRESS", "Testanschrift")
    page = client.get("/impressum").get_data(as_text=True)
    assert "mailto:kontakt@example.org" in page
    assert "Test Betreiber" in page and "Testanschrift" in page


def test_contact_sends_private_dm_and_rejects_reuse(contact_app):
    client, messages, _ = contact_app
    token = csrf(client)
    data = {"csrf": token, "topic": "privacy", "message": "Bitte Auskunft", "reply": "test"}
    assert client.post("/kontakt", data=data).status_code == 200
    assert len(messages) == 1
    content, kwargs = messages[0]
    assert "Datenschutzanfrage" in content and "Bitte Auskunft" in content
    assert kwargs["allowed_mentions"].everyone is False
    assert client.post("/kontakt", data=data).status_code == 400
    assert len(messages) == 1


def test_contact_validation_and_unavailable_bot(contact_app):
    client, messages, bot = contact_app
    token = csrf(client)
    data = {"csrf": token, "topic": "support", "message": "x" * 1501}
    assert client.post("/kontakt", data=data).status_code == 400
    data["message"] = "Problem"
    bot.loop = None
    assert client.post("/kontakt", data=data).status_code == 503
    assert not messages


def test_contact_rate_limit(contact_app):
    client, messages, _ = contact_app
    token = csrf(client)
    for _ in range(5):
        response = client.post("/kontakt", data={
            "csrf": token, "topic": "support", "message": ""
        })
        assert response.status_code == 400
    response = client.post("/kontakt", data={
        "csrf": token, "topic": "support", "message": "Hallo"
    })
    assert response.status_code == 429
    assert not messages
