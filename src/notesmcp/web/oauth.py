"""OAuth sign-in for MCP clients: the discovery documents, the approval page and the guard on
registration, around Veloce's authorization server.

On only with a public https address, since tokens are issued for that address.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from veloce import JSONResponse, RedirectResponse, Request, Response
from veloce.contrib.mcp.authorization import (
    MCPAuthorizationServer,
    register_authorization_server,
)
from veloce.principal import Principal

from notesmcp.security.oauth import (
    AUTHORIZE_PATH,
    REGISTER_PATH,
    RESOURCE_METADATA_PATH,
    SCOPES,
    oauth_address,
    return_place,
)
from notesmcp.security.oauth_approvals import PendingApprovals
from notesmcp.security.request_context import has_valid_session, session_digest
from notesmcp.services import connected_apps
from notesmcp.web import state as app_state

if TYPE_CHECKING:
    from veloce import Veloce

    from notesmcp.aggregator import AggregatorService
    from notesmcp.security.oauth import DatabaseAuthorizationStore

_REGISTRATION_MAX_BYTES: Final = 16 * 1024
_SCRIPT_SCHEMES: Final = frozenset({"javascript", "data", "vbscript", "file", "blob", "about"})
# A browser reads "\" as "/", so such an address can open another host than the one shown.
_UNSAFE_IN_ADDRESS: Final = re.compile(r"[\\\s\x00-\x1f\x7f]")


def install_oauth(app: Veloce, service: AggregatorService) -> None:
    """Add the OAuth routes when this server has an address to issue tokens for."""
    address = oauth_address(app_state.app_settings(app).public_url)
    app.state.oauth_address = address
    app.state.oauth_approvals = PendingApprovals()
    if address is None:
        return
    document = {
        "resource": address.resource,
        "authorization_servers": [address.issuer],
        "scopes_supported": list(SCOPES),
        "bearer_methods_supported": ["header"],
    }

    async def resource_metadata(request: Request) -> Response:
        return JSONResponse(document, headers={"Cache-Control": "no-store"})

    for path in (RESOURCE_METADATA_PATH, f"{RESOURCE_METADATA_PATH}/mcp"):
        app.add_route(path, resource_metadata, methods=["GET"], include_in_schema=False)
    app.add_http_middleware(_check_registration)
    store = connected_apps.authorization_store(service, resource=address.resource)

    async def authenticate(request: Request) -> Principal | Response | None:
        return await _answer(request, store, address.resource)

    register_authorization_server(
        app,
        MCPAuthorizationServer(
            issuer=address.issuer,
            authenticate=authenticate,
            scopes_supported=SCOPES,
            store=store,
        ),
    )


async def _answer(
    request: Request, store: DatabaseAuthorizationStore, resource: str
) -> Principal | Response | None:
    """Who the code is for, None when the owner cancelled, or the page to show first.

    Veloce has already checked the client, its return address, PKCE and the scopes.
    """
    asked = parse_qsl(_query_of(request), keep_blank_values=True)
    query = urlencode([(k, v) for k, v in asked if k != "approval"])
    params = dict(asked)
    if (params.get("resource") or resource).rstrip("/") != resource:
        return _send_back(params, "invalid_target", "this server issues tokens for itself only")
    if not await has_valid_session(request):
        back = quote(f"{AUTHORIZE_PATH}?{query}", safe="")
        return RedirectResponse(url=f"/settings/login?next={back}", status_code=303)
    approvals = app_state.pending_approvals(request.app)
    session, now = session_digest(request), time.monotonic()
    answer = approvals.take(params.get("approval", ""), session=session, query=query, now=now)
    if answer is not None:
        if answer.connection_id is None:
            return None
        return Principal(subject=answer.connection_id, scopes=frozenset(SCOPES))
    client = await store.get_client(params["client_id"])
    scopes = tuple((params.get("scope") or "").split()) or SCOPES
    form = approvals.open(
        session=session, query=query, client_id=params["client_id"], scopes=scopes, now=now
    )
    page: Response = app_state.templates(request).TemplateResponse(
        "settings/approve_app.html",
        {
            "request": request,
            "form_id": form,
            "app_name": (client.client_name if client else None) or "An app",
            "return_to": return_place(params["redirect_uri"]),
        },
        headers={"Cache-Control": "no-store"},
    )
    return page


def _query_of(request: Request) -> str:
    raw = request.query_string
    return raw.decode("latin-1") if isinstance(raw, bytes) else str(raw)


def _send_back(params: dict[str, str], error: str, description: str) -> Response:
    fields = {"error": error, "error_description": description}
    if "state" in params:
        fields["state"] = params["state"]
    target = params["redirect_uri"]
    return RedirectResponse(
        url=f"{target}{'&' if '?' in target else '?'}{urlencode(fields)}", status_code=302
    )


async def _check_registration(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Refuse a registration Veloce would take but no owner could judge: anyone may send one."""
    if request.url.path != REGISTER_PATH or request.method != "POST":
        return await call_next(request)
    if len(await request.body()) > _REGISTRATION_MAX_BYTES:
        return _refused("invalid_client_metadata", "the registration is too large", 413)
    try:
        body = await request.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        if not isinstance(body.get("client_name", ""), str):
            return _refused("invalid_client_metadata", "client_name must be text")
        uris = body.get("redirect_uris")
        for uri in uris if isinstance(uris, list) else []:
            if isinstance(uri, str) and not _is_plain_address(uri):
                return _refused("invalid_redirect_uri", "a redirect_uri cannot be shown safely")
    return await call_next(request)


def _is_plain_address(uri: str) -> bool:
    if _UNSAFE_IN_ADDRESS.search(uri):
        return False
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    return parts.scheme.lower() not in _SCRIPT_SCHEMES and "@" not in parts.netloc


def _refused(error: str, description: str, status: int = 400) -> Response:
    return JSONResponse({"error": error, "error_description": description}, status_code=status)


__all__ = ["install_oauth"]
