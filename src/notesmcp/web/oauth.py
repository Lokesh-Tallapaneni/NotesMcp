"""OAuth sign-in for MCP clients: the discovery documents and Veloce's authorization server.

On only with a public https address, since tokens are issued for that address.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from veloce import JSONResponse, RedirectResponse, Request, Response
from veloce.contrib.mcp.authorization import (
    MCPAuthorizationServer,
    register_authorization_server,
)
from veloce.principal import Principal

from notesmcp.security.oauth import (
    RESOURCE_METADATA_PATH,
    SCOPES,
    DatabaseAuthorizationStore,
    oauth_address,
)
from notesmcp.web import state as app_state

if TYPE_CHECKING:
    from veloce import Veloce

    from notesmcp.aggregator import AggregatorService


def install_oauth(app: Veloce, service: AggregatorService) -> None:
    """Add the OAuth routes when this server has an address to issue tokens for."""
    address = oauth_address(app_state.app_settings(app).public_url)
    app.state.oauth_address = address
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
    register_authorization_server(
        app,
        MCPAuthorizationServer(
            issuer=address.issuer,
            authenticate=_authenticate,
            scopes_supported=SCOPES,
            store=DatabaseAuthorizationStore(
                service.cache, resource=address.resource, clock=service.clock
            ),
        ),
    )


async def _authenticate(request: Request) -> Principal | Response | None:
    return RedirectResponse(url="/settings/login", status_code=303)


__all__ = ["install_oauth"]
