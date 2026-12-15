import base64
import json

from bot.tools.api_key_generator import _service_key_from_env


def jwt_with_role(role):
    payload = base64.urlsafe_b64encode(json.dumps({"role": role}).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


def test_generator_uses_service_role_instead_of_anon(monkeypatch):
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", jwt_with_role("service_role"))
    monkeypatch.setenv("SUPABASE_KEY", jwt_with_role("anon"))
    assert _service_key_from_env() == jwt_with_role("service_role")


def test_generator_rejects_public_keys_and_accepts_secret(monkeypatch):
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "")
    monkeypatch.setenv("SUPABASE_KEY", jwt_with_role("anon"))
    assert _service_key_from_env() == ""
    monkeypatch.setenv("SUPABASE_KEY", "sb_publishable_test")
    assert _service_key_from_env() == ""
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "sb_secret_test")
    assert _service_key_from_env() == "sb_secret_test"


def test_generator_accepts_legacy_service_key(monkeypatch):
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "")
    monkeypatch.setenv("SUPABASE_KEY", jwt_with_role("service_role"))
    assert _service_key_from_env() == jwt_with_role("service_role")
