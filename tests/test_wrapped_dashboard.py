from pathlib import Path
from types import SimpleNamespace

from flask import Flask, session

from bot.core.web_app.flask_app import wrapped_routes


class Query:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.saved = None

    def select(self, *_args):
        return self

    def eq(self, *_args):
        return self

    def gte(self, *_args):
        return self

    def lt(self, *_args):
        return self

    def upsert(self, payload, **_kwargs):
        self.saved = payload
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows)


def make_client(monkeypatch, user):
    templates = Path(__file__).resolve().parents[1] / "bot/core/web_app/flask_app/templates"
    app = Flask(__name__, template_folder=str(templates))
    app.secret_key = "test"
    for endpoint in ("dashboard", "tickets", "applications", "moderation", "user_profile_page"):
        app.add_url_rule("/stub/" + endpoint, endpoint, lambda: "")
    queries = []

    def table(name):
        query = Query([{"activity_date": "2025-01-01", "messages": 3}])
        queries.append((name, query))
        return query

    wrapped_routes.register_wrapped_routes(
        app, lambda f: f, table, lambda _u: False,
        lambda _u, sid: 2 if sid == "admin" else 0,
        lambda: ["admin", "member"], lambda sid: {"name": sid},
        SimpleNamespace(error=lambda *_args: None),
        lambda *_args: Query({"totals": {"messages": 10}}),
    )
    client = app.test_client()
    with client.session_transaction() as state:
        state["user"] = user
    return client, queries


def test_release_and_server_overview_require_server_admin(monkeypatch):
    client, queries = make_client(monkeypatch, {
        "id": "123", "server_roles": {"admin": ["role"], "member": []},
    })
    assert client.get("/api/wrapped/overview?server_id=member&year=2025").status_code == 403
    assert client.post("/api/wrapped/release", json={"server_id": "member", "year": 2025}).status_code == 403
    assert client.post("/api/wrapped/release", json={"server_id": "admin", "year": 1}).status_code == 400
    assert client.post("/api/wrapped/release", json={"server_id": "admin", "year": 2025}).status_code == 200
    assert queries[-1][1].saved == {"server_id": "admin", "year": 2025, "released_by": "123"}
    assert client.get("/api/wrapped/overview?server_id=admin&year=2025").status_code == 200
    page = client.get("/dashboard/wrapped?server_id=admin")
    assert page.status_code == 200
    assert b"wrappedRelease" in page.data


def test_personal_overview_only_uses_authorized_servers(monkeypatch):
    client, queries = make_client(monkeypatch, {
        "id": "123", "server_roles": {"admin": ["role"], "member": []},
    })
    response = client.get("/api/wrapped/user/456?year=2025")
    assert response.status_code == 200
    assert [s["server_id"] for s in response.json["summaries"]] == ["admin"]
    response = client.get("/api/wrapped/user/123?year=2025")
    assert [s["server_id"] for s in response.json["summaries"]] == ["admin", "member"]
