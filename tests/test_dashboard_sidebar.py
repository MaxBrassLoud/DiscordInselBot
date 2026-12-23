"""Navigation must stay identical when moving between dashboard sections."""
import os
import re
from pathlib import Path

import pytest
from flask import render_template

os.environ.setdefault("FLASK_SECRET_KEY", "test-dashboard-secret-key-32-chars!")
os.environ.setdefault("VOTER_SALT", "test-dashboard-voter-salt")

from bot.core.web_app.flask_app import app as web
from bot.core.setup_catalog import SETUP_GROUPS

@pytest.mark.parametrize("owner,moderator", [(True, True), (False, True), (False, False)])
def test_every_sidebar_matches_tickets_despite_page_specific_context(monkeypatch, owner, moderator):
    monkeypatch.setattr(web, "_is_mbl", lambda user: owner)
    monkeypatch.setattr(web, "has_moderation_access", lambda user: moderator)
    folder = Path(web.app.root_path) / web.app.template_folder
    pages = [p for p in folder.glob("*.html")
             if "include '_dashboard_sidebar.html'" in p.read_text(encoding="utf-8")]
    assert len(pages) >= 28
    reference = None
    for page in pages:
        path = "/dashboard/setup/events" if page.name.startswith("setup_") else "/dashboard/tickets"
        with web.app.test_request_context(path + "?server_id=123"):
            web.session["user"] = {"id": "1", "username": "Test", "avatar": "/avatar.png"}
            html = render_template(page.name, server_id="123", active_tab="tickets",
                                   user=web.session["user"], is_mbl=False, moderation_access=False,
                                   setup_groups=SETUP_GROUPS, year=2026, servers=[],
                                   ticket_id=1, app_id=1, token="test-token")
        assert html.count('id="sidebar"') == 1, page.name
        nav = re.search(r'<nav class="sidebar-nav">(.*?)</nav>', html, re.S).group(1)
        # The selected item may change; order, targets, icons and labels may not.
        nav = re.sub(r'\bactive\b', '', nav)
        nav = re.sub(r'\s+', ' ', nav).strip()
        if reference is None:
            reference = nav
        assert nav == reference, page.name
        assert ('Voting Creator' in nav) == owner
        assert ('Moderationslogs' in nav) == (owner or moderator)
        assert 'Startseite' in nav and 'Konfiguration' in nav


def test_feature_board_returns_to_dashboard(monkeypatch):
    monkeypatch.setattr(web, "_is_mbl", lambda user: True)
    with web.app.test_request_context("/dashboard/features"):
        web.session["user"] = {"id": "1", "username": "Test"}
        html = render_template("feature_board.html", user=web.session["user"])
    assert '<a href="/dashboard" class="back-link">' in html
    assert '<a href="/dashboard/setup" class="back-link">' not in html
