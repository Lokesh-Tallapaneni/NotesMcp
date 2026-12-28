"""What one request carries that both gates ask about: the master key, the settings store, the
Settings session cookie, whether managed agents exist, and the caller's address.

Its own module so the API-key gate and the dashboard gate can both use it without importing
each other.
"""

from __future__ import annotations

import hashlib
import os
from typing import TYPE_CHECKING

from veloce import Request, WebSocket

from notesmcp.security.session import COOKIE_NAME, verify
from notesmcp.security.trust import request_policy

if TYPE_CHECKING:
    from notesmcp.security.settings_store import AppSettingsStore


def resolve_master_key(request: Request) -> str:
    """Return the active master key: ``app.state.master_key`` first, env fallback.

    The key legitimately originates from three places (env var, ``master.key``
    file, first-boot auto-generation — see ``credentials/master_key.py``).
    ``create_app`` stores the resolved ``MasterKey`` on ``app.state``; reading
    the env var alone would wrongly treat file/auto-sourced keys as absent.
    """
    state = getattr(getattr(request, "app", None), "state", None)
    mk_obj = getattr(state, "master_key", None)
    value = getattr(mk_obj, "value", None)
    if value:
        return str(value)
    return os.environ.get("NOTESMCP_MASTER_KEY", "")


def settings_store(request: Request | WebSocket) -> AppSettingsStore | None:
    state = getattr(getattr(request, "app", None), "state", None)
    store: AppSettingsStore | None = getattr(state, "app_settings_store", None)
    return store


async def session_epoch(request: Request) -> int:
    """The current session epoch (0 when the app keeps no settings store)."""
    store = settings_store(request)
    return (await store.snapshot()).session_epoch if store is not None else 0


def session_digest(request: Request) -> str:
    """Names the browser session a request came with, without keeping its cookie."""
    return hashlib.sha256((request.cookies.get(COOKIE_NAME) or "").encode()).hexdigest()


async def has_valid_session(request: Request) -> bool:
    """True when the request carries a Settings session cookie that is still valid."""
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie:
        return False
    # The gates and the rate limiter all ask; check each cookie once per request.
    state = getattr(request, "state", None)
    checked = getattr(state, "session_checked", None)
    if checked is not None and checked[0] == cookie:
        return bool(checked[1])
    master_key = resolve_master_key(request)
    store = settings_store(request)
    snap = await store.snapshot() if store is not None else None
    valid = verify(
        cookie,
        master_key=master_key,
        epoch=snap.session_epoch if snap else 0,
        signed_out=snap.signed_out_sessions if snap else frozenset(),
    )
    if state is not None:
        state.session_checked = (cookie, valid)
    return valid


async def agents_present(request: Request | WebSocket) -> bool:
    """True while managed agents exist: then a keyless call from this computer is not the person."""
    store = settings_store(request)
    return store is not None and (await store.snapshot()).agents_present


def peer_host(request: Request | WebSocket) -> str:
    """The socket peer's address ("" when unknown)."""
    return str(getattr(getattr(request, "client", None), "host", None) or "")


def client_address(request: Request) -> str:
    """The caller's address under the process trust policy (declared or same-box proxies)."""
    return request_policy(request).client_address(peer_host(request), request.headers)
