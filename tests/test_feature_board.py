"""Feature board API behaviour without external services."""

from copy import deepcopy
from types import SimpleNamespace

import pytest
from flask import Flask

from bot.core.web_app.flask_app import feature_suggest_routes as routes


class FakeStore:
    def __init__(self):
        self.rows = {
            "feature_suggestions": [
                {"id": 1, "title": "Test", "status": "accepted",
                 "priority": "normal", "creator_id": "owner"},
                {"id": 2, "title": "Zwei", "status": "proposed",
                 "priority": "bug", "creator_id": "other"},
            ],
            "feature_suggestion_comments": [
                {"id": 10, "suggestion_id": 1, "content": "Notiz"},
            ],
        }
        self.queries = []

    def table(self, name):
        return FakeQuery(self, name)


class FakeQuery:
    def __init__(self, store, name):
        self.store, self.name = store, name
        self.filters = []
        self.changes = None

    def select(self, *_args):
        return self

    def order(self, *_args, **_kwargs):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def update(self, changes):
        self.changes = changes
        return self

    def insert(self, row):
        self.store.rows[self.name].append(dict(row))
        return self

    def execute(self):
        self.store.queries.append(self.name)
        rows = [row for row in self.store.rows[self.name]
                if all(row.get(key) == value for key, value in self.filters)]
        if self.changes is not None:
            for row in rows:
                row.update(self.changes)
        return SimpleNamespace(data=deepcopy(rows))


@pytest.fixture
def board(monkeypatch):
    store = FakeStore()
    monkeypatch.setattr(routes, "get_supabase", lambda: store)
    monkeypatch.setattr(routes, "MBL_ID", "owner")
    app = Flask(__name__)
    app.secret_key = "test-key"
    routes.register_feature_suggest_routes(app, lambda f: f)
    client = app.test_client()
    with client.session_transaction() as session:
        session["user"] = {"id": "owner", "username": "Owner"}
    return client, store


def test_summary_avoids_history_queries_and_full_list_remains_compatible(board):
    client, store = board
    response = client.get("/api/features?summary=1")
    assert response.status_code == 200
    assert len(response.json["suggestions"]) == 2
    assert "comments" not in response.json["suggestions"][0]
    assert store.queries == ["feature_suggestions"]

    store.queries.clear()
    full = client.get("/api/features").json["suggestions"]
    assert full[0]["comments"][0]["content"] == "Notiz"
    assert full[1]["comments"] == []
    assert store.queries.count("feature_suggestion_comments") == 2


def test_detail_loads_only_requested_history_and_checks_access(board):
    client, store = board
    response = client.get("/api/features/1")
    assert response.json["suggestion"]["comments"][0]["content"] == "Notiz"
    assert store.queries == ["feature_suggestions", "feature_suggestion_comments"]
    assert client.get("/api/features/999").status_code == 404
    with client.session_transaction() as session:
        session["user"] = {"id": "other"}
    assert client.get("/api/features/1").status_code == 403
    assert client.get("/api/features?summary=1").status_code == 403
    with client.session_transaction() as session:
        session.clear()
    assert client.get("/api/features/1").status_code == 401


def test_status_update_validates_and_records_history(board):
    client, store = board
    assert client.patch("/api/features/1", json={"status": "invalid"}).status_code == 400
    assert client.patch("/api/features/1", json={"priority": "invalid"}).status_code == 400
    assert store.rows["feature_suggestions"][0]["status"] == "accepted"
    response = client.patch("/api/features/1", json={"status": "in_progress", "comment": "Start"})
    assert response.status_code == 200
    assert store.rows["feature_suggestions"][0]["status"] == "in_progress"
    assert store.rows["feature_suggestion_comments"][-1]["from_status"] == "accepted"
    assert store.rows["feature_suggestion_comments"][-1]["content"] == "Start"
