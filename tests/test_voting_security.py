"""Regression test for server-side voting authorization.

The web application reads configuration at import time.  Run this test in a
fresh interpreter so it cannot interfere with the existing Discord test fakes.
"""

import os
import subprocess
import sys


def test_voter_allow_list_and_guild_membership_are_enforced():
    code = """
from bot.core.web_app.flask_app import voting_routes

voting_routes._get_guild_member = lambda *_: None
assert not voting_routes._is_allowed_voter({'allowed_users': 'ALL', 'server_id': '123'}, '456')

voting_routes._get_guild_member = lambda *_: {'user': {'id': '456'}}
assert not voting_routes._is_allowed_voter({'allowed_users': '111,222', 'server_id': '123'}, '456')
assert voting_routes._is_allowed_voter({'allowed_users': '111,222', 'server_id': '123'}, '222')
"""
    env = os.environ | {"VOTER_SALT": "test-salt-that-is-not-used-in-production"}
    result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
