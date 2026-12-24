"""Per-request gating: IP allowlist (CIDR), origin allowlist, optional master-key gate.

Default behavior is permissive — empty allowlists / disabled master-key gate let
everything through (matches current behavior). Once an operator configures
restrictions via /settings/security, this middleware enforces them.

Gate failures raise structured exceptions (Forbidden / SessionExpired); the
web layer's exception handlers turn those into HTTP responses.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TYPE_CHECKING
from urllib.parse import quote, urlparse

from veloce import RedirectResponse, Request, Response, WebSocket

from notesmcp.core.paths import DESKTOP_PREFIX
from notesmcp.security.api_key_middleware import is_gated_path, is_loopback_peer
from notesmcp.security.errors import Forbidden, SessionExpired, error_response
from notesmcp.security.session import COOKIE_NAME, verify
from notesmcp.security.settings_store import AppSettings
from notesmcp.security.trust import request_policy

if TYPE_CHECKING:
    from notesmcp.security.settings_store import AppSettingsStore


# Paths exempt from the ENTIRE gate: /health must stay probeable by load
# balancers, and provider webhooks authenticate via HMAC signatures (they
# carry no cookies and arrive from provider IP ranges the operator cannot
# reasonably allowlist). Static assets are needed to render the login page. The desktop app's
# controls check the caller is on this computer and carry the running app's per-run token.
_GATE_EXEMPT_PREFIXES: tuple[str, ...] = ("/webhooks/", "/static/")
_GATE_EXEMPT_EXACT: frozenset[str] = frozenset(
    {"/healthz", "/readyz", f"{DESKTOP_PREFIX}/show", f"{DESKTOP_PREFIX}/quit"}
)


Gate = Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]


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


def _settings_store(request: Request | WebSocket) -> AppSettingsStore | None:
    state = getattr(getattr(request, "app", None), "state", None)
    store: AppSettingsStore | None = getattr(state, "app_settings_store", None)
    return store


async def session_epoch(request: Request) -> int:
    """The current session epoch (0 when the app keeps no settings store)."""
    store = _settings_store(request)
    return (await store.snapshot()).session_epoch if store is not None else 0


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
    store = _settings_store(request)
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
    store = _settings_store(request)
    return store is not None and (await store.snapshot()).agents_present


async def revoke_sessions(request: Request) -> None:
    """Sign out every browser: cookies issued before now stop verifying."""
    store = _settings_store(request)
    if store is not None:
        await store.bump_session_epoch()


def may_read_items(request: Request) -> bool:
    """True when this caller could read items through the API without a key header.

    That is a signed-in Settings session, or this machine when keys are not required. Pages use it
    before revealing anything about an item; everyone else gets the same answer for every id.
    """
    if getattr(request.state, "signed_in", False):
        return True
    if getattr(request.state, "agents_present", False):
        return False
    local = is_loopback_peer(
        getattr(request, "client", None), request.headers, policy=request_policy(request)
    )
    return local and not request_policy(request).require_auth


def _is_disabled(conn: Request | WebSocket) -> bool:
    """The lockout escape hatch (``disable_gating``) is on."""
    return request_policy(conn).gating_disabled


def client_ip(request: Request | WebSocket, *, trust_proxy: bool) -> str:
    """Return the client IP the allowlist should check.

    Declared proxies (``NOTESMCP_TRUSTED_PROXIES``) are always believed; ``trust_proxy=True``
    (the Access control toggle) adds a same-box proxy. Only the RIGHT-most
    ``X-Forwarded-For`` entry is read: the value our immediate trusted proxy appended. The
    left-most entry is attacker-controlled, so trusting it would let any remote client satisfy
    an IP allowlist.
    """
    policy = request_policy(request)
    if trust_proxy:
        policy = replace(policy, trust_proxy_headers=True)
    return policy.client_address(peer_host(request), request.headers)


def peer_host(request: Request | WebSocket) -> str:
    """The socket peer's address ("" when unknown)."""
    return str(getattr(getattr(request, "client", None), "host", None) or "")


def client_address(request: Request) -> str:
    """The caller's address under the process trust policy (declared or same-box proxies)."""
    return request_policy(request).client_address(peer_host(request), request.headers)


def is_https_request(request: Request) -> bool:
    """True when the browser used https, directly or through a trusted proxy."""
    return request_policy(request).is_https(request.url.scheme, peer_host(request), request.headers)


def ip_allowed(ip: str, allowed_cidrs: tuple[str, ...]) -> bool:
    if not allowed_cidrs:
        return True
    if not ip:
        return False
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for cidr in allowed_cidrs:
        try:
            if addr in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def request_origin(request: Request | WebSocket) -> str | None:
    """Return scheme://host[:port] from the Origin or Referer header, else None."""
    origin: str | None = request.headers.get("origin")
    if origin:
        return origin.rstrip("/")
    ref: str | None = request.headers.get("referer")
    if not ref:
        return None
    parsed = urlparse(ref)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return None


def _origin_allowed(origin: str | None, allowed: tuple[str, ...]) -> bool:
    if not allowed or origin is None:
        return True
    return origin in allowed


def forbidden_response(exc: Forbidden) -> Response:
    return error_response("forbidden", exc.reason, 403)


def session_expired_response(exc: SessionExpired) -> Response:
    return RedirectResponse(
        url=f"/settings/login?next={quote(exc.next_path)}",
        status_code=303,
    )


def _session_check_applies(path: str) -> bool:
    """True if the master-key session check covers ``path``.

    Only browser-facing dashboard pages are session-gated. Everything the API-key gate covers
    (API, MCP, metrics, the API description) carries its own key auth; IP/origin checks still
    apply to it, but a cookie check would turn every keyed client into a login redirect.
    """
    return not is_gated_path(path)


# Pages a remote browser may reach without a session when "anyone on this computer" is set:
# first-run setup guards itself (this computer plus a one-time token), and signing out needs none.
_OPEN_TO_REMOTE_WITHOUT_SESSION = ("/setup", "/settings/logout")


def network_refusal(conn: Request | WebSocket, cfg: AppSettings) -> str | None:
    """Why the IP or origin allowlist refuses ``conn`` (a request or a WebSocket), else None.

    None too while gating is switched off (``disable_gating``).
    """
    if _is_disabled(conn):
        return None
    if not ip_allowed(client_ip(conn, trust_proxy=cfg.trust_proxy_headers), cfg.allowed_ips):
        return "ip_not_allowed"
    if not _origin_allowed(request_origin(conn), cfg.allowed_origins):
        return "origin_not_allowed"
    return None


def _check(request: Request, cfg: AppSettings) -> None:
    """Raise Forbidden or SessionExpired if `request` fails any active check."""
    path = request.url.path
    refusal = network_refusal(request, cfg)
    if refusal is not None:
        raise Forbidden(reason=refusal)
    remote = not is_loopback_peer(request.client, request.headers, policy=request_policy(request))
    needs_session = cfg.require_master_key_for_dashboard or (
        (remote or cfg.agents_present) and not path.startswith(_OPEN_TO_REMOTE_WITHOUT_SESSION)
    )
    if needs_session and _session_check_applies(path):
        mk = resolve_master_key(request)
        cookie = request.cookies.get(COOKIE_NAME)
        if not verify(
            cookie, master_key=mk, epoch=cfg.session_epoch, signed_out=cfg.signed_out_sessions
        ):
            raise SessionExpired(next_path=path)


def build_gate(store: AppSettingsStore) -> Gate:
    """Build the per-request gating middleware bound to `store`.

    Veloce dispatches its registered ``exception_handler`` table only for
    exceptions raised inside route handlers. Middleware runs outside that
    catch, so the gate catches its own structured exceptions here and uses
    the shared response builders to produce the HTTP response. Both the
    web-layer exception handlers and this catch path share the same
    response builders, so future routes that ``raise Forbidden(...)`` get
    identical output.
    """

    async def gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if _is_disabled(request):
            return await call_next(request)

        path = request.url.path

        # Checked before the settings snapshot so probes still answer when the database is down.
        # The login route is always reachable so the operator can sign in. Liveness, HMAC-verified
        # webhooks, and static assets bypass the gate entirely — see _GATE_EXEMPT_* rationale.
        if (
            path.startswith("/settings/login")
            or path in _GATE_EXEMPT_EXACT
            or path.startswith(_GATE_EXEMPT_PREFIXES)
        ):
            return await call_next(request)

        cfg = await store.snapshot()

        try:
            _check(request, cfg)
        except Forbidden as exc:
            return forbidden_response(exc)
        except SessionExpired as exc:
            return session_expired_response(exc)

        # Pages read this to decide what a signed-out visitor may see (the auto-key banner).
        request.state.signed_in = await has_valid_session(request)
        request.state.agents_present = cfg.agents_present
        return await call_next(request)

    return gate


__all__ = [
    "build_gate",
    "client_ip",
    "forbidden_response",
    "request_origin",
    "resolve_master_key",
    "session_expired_response",
]
