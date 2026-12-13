"""Unit tests for the service-role/RLS client separation."""

import importlib.util
import sys
from pathlib import Path

# Legacy tests install a minimal double under the canonical import name and
# resolve it dynamically during their test methods.  Load the actual module
# under a private test-only name instead of disturbing that double.
_SOURCE = Path(__file__).parents[1] / "bot" / "core" / "supabase_client.py"
_SPEC = importlib.util.spec_from_file_location("_rls_supabase_client_test", _SOURCE)
assert _SPEC and _SPEC.loader
supabase_client = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = supabase_client
_SPEC.loader.exec_module(supabase_client)


def _reset_client_state():
    supabase_client._service_client = None
    supabase_client._supabase_url = ""
    supabase_client._public_key = ""


def test_request_bound_token_uses_public_key_and_rls_client(monkeypatch):
    _reset_client_state()
    calls = []

    def fake_create_client(url, key, *, options):
        client = {"url": url, "key": key, "options": options}
        calls.append(client)
        return client

    monkeypatch.setattr(supabase_client, "create_client", fake_create_client)
    try:
        supabase_client.init_supabase(
            "https://project.supabase.co", "service-role-key", "public-key"
        )
        service_client = supabase_client.get_supabase()

        markers = supabase_client.bind_user_access_token("user-jwt")
        try:
            rls_client = supabase_client.get_supabase()
            # The per-request client must not inherit the service key.
            assert rls_client["key"] == "public-key"
            assert rls_client["options"].headers == {
                "Authorization": "Bearer user-jwt"
            }
            assert supabase_client.get_supabase() is rls_client
        finally:
            supabase_client.reset_user_access_token(markers)

        assert supabase_client.get_supabase() is service_client
        assert service_client["key"] == "service-role-key"
    finally:
        _reset_client_state()


def test_rls_client_requires_a_public_key(monkeypatch):
    _reset_client_state()
    monkeypatch.setattr(supabase_client, "create_client", lambda *args, **kwargs: object())
    try:
        supabase_client.init_supabase("https://project.supabase.co", "service-role-key")
        try:
            supabase_client.create_rls_client("user-jwt")
        except RuntimeError as error:
            assert "SUPABASE_PUBLIC_KEY" in str(error)
        else:
            raise AssertionError("An RLS client without a public key must fail")
    finally:
        _reset_client_state()


def test_supabase_sdk_keeps_the_user_jwt_for_rls_queries():
    """Guard against SDK defaults replacing the user Authorization header."""
    _reset_client_state()
    service_key = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.signature"
    public_key = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.signature"
    user_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyIn0.signature"
    try:
        supabase_client.init_supabase(
            "https://project.supabase.co", service_key, public_key
        )
        client = supabase_client.create_rls_client(user_jwt)
        assert client.options.headers["apiKey"] == public_key
        assert client.options.headers["Authorization"] == f"Bearer {user_jwt}"
    finally:
        _reset_client_state()
