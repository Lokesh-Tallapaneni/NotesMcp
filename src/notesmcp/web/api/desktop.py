"""What the packaged desktop app does for itself over loopback (HTTP only, never MCP tools).

Each route needs the running app's per-run token, which only processes of this user can read from
the data folder, and a caller on this computer. They sit outside the API prefix, so the API-key gate
(which refuses a keyless call from this computer while agents exist) never stands before the token.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable
from typing import Annotated

from veloce import APIRouter, Header, Request

from notesmcp.core.errors import LocalCallerRequiredError, NotFoundError
from notesmcp.security.api_key_middleware import is_loopback_peer
from notesmcp.security.trust import request_policy

router = APIRouter(prefix="/desktop", tags=["desktop"])
root_routers = (router,)
DesktopToken = Annotated[str, Header(alias="X-NotesMCP-Desktop")]


def _desktop_action(request: Request, token: str, name: str) -> Callable[[], None]:
    """The running app's ``name`` callback, after checking the caller and its token."""
    expected = request.app.state.get("desktop_token")
    action = request.app.state.get(name)
    if not expected or action is None:
        raise NotFoundError("the NotesMCP desktop app is not running")
    loopback = is_loopback_peer(request.client, request.headers, policy=request_policy(request))
    if not loopback or not hmac.compare_digest(token.encode(), str(expected).encode()):
        raise LocalCallerRequiredError("control the desktop app")
    callback: Callable[[], None] = action
    return callback


@router.post("/show", status_code=204)
async def desktop_show(request: Request, token: DesktopToken = "") -> None:
    """Bring the desktop window forward (a second launch asks this, then exits)."""
    _desktop_action(request, token, "desktop_show")()


@router.post("/quit", status_code=204)
async def desktop_quit(request: Request, token: DesktopToken = "") -> None:
    """Stop the desktop app: the server, the window and the tray icon."""
    _desktop_action(request, token, "desktop_quit")()


__all__ = ["root_routers", "router"]
