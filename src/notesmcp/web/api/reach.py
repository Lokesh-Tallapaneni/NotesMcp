"""Who can reach this NotesMCP, and restarting to apply it (Settings, Network; HTTP only).

The desktop app adds ``desktop_restart``, ``desktop_autostart`` and ``desktop_set_autostart`` to
the app state; outside it, restart and start-at-sign-in are refused.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated, Any, Literal

from veloce import APIRouter, Body, Request

from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.desktop.caddy import install_caddy
from notesmcp.services import reach as service
from notesmcp.services.reach import ReachView
from notesmcp.web import state as app_state
from notesmcp.web.deps import Agg, Flag, needs_person, needs_scope, read_flag
from notesmcp.web.schemas import ReachResponse, StartAtSignInResponse

router = APIRouter(prefix="/settings", tags=["settings"])
_RESTART_DELAY_SECS = 0.3  # the answer reaches the page before the server stops


def _desktop(request: Request, name: str) -> Callable[..., Any] | None:
    found: Callable[..., Any] | None = request.app.state.get(name)
    return found


def _start_at_sign_in(request: Request) -> bool | None:
    enabled = _desktop(request, "desktop_autostart")
    return bool(enabled()) if enabled is not None else None


def _https_problem(request: Request) -> str | None:
    caddy = request.app.state.get("caddy")
    if caddy is not None:
        problem: str | None = caddy.problem()
        return problem
    found: str | None = request.app.state.get("https_problem")
    return found


def _answer(view: ReachView) -> ReachResponse:
    return ReachResponse.model_validate(asdict(view))


@router.get("/reach", dependencies=[needs_scope("admin"), needs_person("see who can reach")])
async def settings_reach(request: Request) -> ReachResponse:
    """Who can reach this NotesMCP, and whether a restart is needed to apply it."""
    running = app_state.app_settings(request.app)
    return _answer(
        service.read_reach(
            running,
            start_at_sign_in=_start_at_sign_in(request),
            https_problem=_https_problem(request),
        )
    )


@router.put(
    "/reach",
    dependencies=[needs_scope("admin"), needs_person("change who can reach NotesMCP")],
)
async def settings_reach_put(
    request: Request,
    agg: Agg,
    mode: Annotated[Literal["local", "home", "internet"], Body(embed=True)],
    via: Annotated[Literal["domain", "tunnel"] | None, Body(None, embed=True)] = None,
    public_url: Annotated[str | None, Body(None, embed=True)] = None,
) -> ReachResponse:
    """Save who can reach this NotesMCP; home mode answers the phone's QR code and key once."""
    view = await service.save_reach(
        agg,
        app_state.app_settings(request.app),
        mode=mode,
        via=via,
        public_url=public_url,
        start_at_sign_in=_start_at_sign_in(request),
        install_https=install_caddy,
    )
    return _answer(view)


@router.post(
    "/restart",
    status_code=202,
    dependencies=[needs_scope("admin"), needs_person("restart NotesMCP")],
)
async def settings_restart(request: Request) -> None:
    """Restart the desktop app's server so a saved choice applies; the page reconnects."""
    restart = _desktop(request, "desktop_restart")
    if restart is None:
        raise ConflictError(
            "restart NotesMCP yourself to apply this (stop it and start it again)",
            details={"reason": "not_desktop"},
        )
    # Off the server's own loop: restarting stops and joins the thread this loop runs on.
    threading.Timer(_RESTART_DELAY_SECS, restart).start()


@router.put(
    "/start-at-sign-in",
    dependencies=[needs_scope("admin"), needs_person("change start at sign-in")],
)
async def settings_start_at_sign_in(
    request: Request, enabled: Annotated[Flag, Body(embed=True)]
) -> StartAtSignInResponse:
    """Start the desktop app (in the tray) when you sign in to this computer."""
    set_autostart = _desktop(request, "desktop_set_autostart")
    if set_autostart is None:
        raise NotFoundError("starting at sign-in is part of the NotesMCP desktop app")
    on = read_flag(enabled, "enabled")
    await asyncio.to_thread(set_autostart, on)
    return StartAtSignInResponse(enabled=on)


__all__ = ["router"]
