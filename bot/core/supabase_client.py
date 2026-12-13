"""Supabase clients with explicit service and request-scoped RLS modes.

Background bot jobs need the service role because they maintain Discord data.
Web requests must *not* silently inherit that privilege: while a Supabase Auth
access token is bound to the current request, :func:`get_supabase` returns a
fresh client whose ``Authorization`` header contains that user's JWT.  Postgres
therefore applies the project's RLS policies as intended.
"""

from __future__ import annotations

import threading
from contextvars import ContextVar, Token

from supabase import Client, ClientOptions, create_client

_service_client: Client | None = None
_supabase_url = ""
_public_key = ""
_lock = threading.Lock()

_request_access_token: ContextVar[str | None] = ContextVar(
    "supabase_request_access_token", default=None
)
_request_client: ContextVar[Client | None] = ContextVar(
    "supabase_request_client", default=None
)


def init_supabase(url: str, key: str, public_key: str | None = None) -> None:
    """Initialise the backend-only service client.

    ``key`` must be a Supabase ``service_role``/secret key and must never be
    sent to a browser.  ``public_key`` is the project's publishable (or legacy
    anon) key and is used only together with an end-user JWT for RLS queries.
    """
    global _service_client, _supabase_url, _public_key
    if not url or not key:
        raise RuntimeError("SUPABASE_URL und SUPABASE_SERVICE_ROLE_KEY fehlen.")
    with _lock:
        if _service_client is None:
            _service_client = create_client(
                url,
                key,
                options=ClientOptions(auto_refresh_token=False, persist_session=False),
            )
            _supabase_url = url
            _public_key = public_key or ""


def get_service_supabase() -> Client:
    """Return the privileged client for Discord bot/system maintenance only."""
    if _service_client is None:
        raise RuntimeError("Supabase not initialized. Call init_supabase() first.")
    return _service_client


def create_rls_client(access_token: str) -> Client:
    """Create a non-privileged client that executes queries as one Auth user."""
    if not access_token:
        raise ValueError("A Supabase access token is required for an RLS client.")
    if not _supabase_url or not _public_key:
        raise RuntimeError(
            "RLS client unavailable. Set SUPABASE_PUBLIC_KEY (or SUPABASE_ANON_KEY) "
            "when initialising Supabase."
        )
    return create_client(
        _supabase_url,
        _public_key,
        options=ClientOptions(
            headers={"Authorization": f"Bearer {access_token}"},
            auto_refresh_token=False,
            persist_session=False,
        ),
    )


def bind_user_access_token(access_token: str) -> tuple[Token, Token]:
    """Bind an Auth JWT to the current request/thread and return reset tokens."""
    token_marker = _request_access_token.set(access_token)
    client_marker = _request_client.set(None)
    return token_marker, client_marker


def reset_user_access_token(markers: tuple[Token, Token]) -> None:
    """Remove a request-scoped JWT after Flask has completed the response."""
    token_marker, client_marker = markers
    _request_client.reset(client_marker)
    _request_access_token.reset(token_marker)


def get_supabase() -> Client:
    """Return the RLS client in a web request, otherwise the service client.

    This compatibility entry point keeps existing bot modules working while
    making Flask modules RLS-aware without a fragile route-by-route rewrite.
    New background code should prefer :func:`get_service_supabase` explicitly.
    """
    access_token = _request_access_token.get()
    if not access_token:
        return get_service_supabase()
    client = _request_client.get()
    if client is None:
        client = create_rls_client(access_token)
        _request_client.set(client)
    return client
