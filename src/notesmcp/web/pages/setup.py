"""First-run setup: choose the sign-in password on this computer, guarded by a console token."""

from __future__ import annotations

import asyncio
import hmac
from dataclasses import replace
from typing import Any

from veloce import APIRouter, RedirectResponse, Request

from notesmcp.core.errors import PasswordRefused
from notesmcp.security.request_context import resolve_master_key
from notesmcp.security.settings_auth import login_is_loopback
from notesmcp.services.settings import check_new_password
from notesmcp.web import state as app_state
from notesmcp.web.pages.settings.security import start_session

router = APIRouter(tags=["setup"])

_A_YEAR = 365 * 24 * 3600


def _token_ok(request: Request, presented: str) -> bool:
    expected = str(request.app.state.get("setup_token") or "")
    return bool(expected) and hmac.compare_digest(presented.encode(), expected.encode())


async def _page(
    request: Request,
    *,
    token: str,
    error: str | None = None,
    status: int = 200,
    gate: str = "signed-in",
) -> Any:
    return app_state.templates(request).TemplateResponse(
        "settings/setup.html",
        {"request": request, "token": token, "error": error, "gate": gate},
        status_code=status,
    )


async def _gate(request: Request, token: str) -> Any | None:
    """A response when setup must not run, else None."""
    store = app_state.settings_store(request)
    if store is None:
        return RedirectResponse(url="/settings/login", status_code=303)
    if await store.password_hash() is not None:
        return RedirectResponse(url="/settings/login", status_code=303)  # already done
    # A visitor on this computer only lacks the code; telling them to go to this computer misleads.
    reason = (
        "remote"
        if not login_is_loopback(request)
        else "no_token"
        if not _token_ok(request, token)
        else None
    )
    if reason is not None:
        return app_state.templates(request).TemplateResponse(
            "settings/setup.html",
            {
                "request": request,
                "token": "",
                "error": None,
                "blocked": reason,
                "had_token": bool(token),
            },
            status_code=403,
        )
    return None


@router.get("/setup")
async def setup_get(request: Request) -> Any:
    token = request.query_params.get("token") or ""
    return await _gate(request, token) or await _page(request, token=token)


@router.get("/setup/later")
async def setup_later(request: Request) -> RedirectResponse:
    """Put setup off in this browser: / opens Today, and the setup link still works."""
    resp = RedirectResponse(url="/today", status_code=303)
    resp.set_cookie(
        app_state.SETUP_LATER_COOKIE, "1", max_age=_A_YEAR, httponly=True, samesite="lax"
    )
    return resp


@router.post("/setup")
async def setup_post(request: Request) -> Any:
    form = await request.form()
    token = str(form.get("token") or "")
    blocked = await _gate(request, token)
    if blocked is not None:
        return blocked
    store = app_state.settings_store(request)
    assert store is not None  # _gate returned for a missing store
    # A refused form comes back with the gate the person chose, not the default.
    gate = "this-computer" if form.get("gate") == "this-computer" else "signed-in"
    mk = resolve_master_key(request)
    if not mk:
        # A session cookie signed with an empty key would be worthless; refuse rather than pretend.
        return await _page(
            request,
            token=token,
            error="NotesMCP has no master key to sign sessions with. Restart it and try again.",
            status=500,
            gate=gate,
        )
    try:
        # scrypt takes about half a second by design, so it runs off the event loop.
        encoded = await asyncio.to_thread(
            check_new_password,
            existing_hash=None,
            current="",
            new_password=str(form.get("password") or ""),
            confirm=str(form.get("confirm") or ""),
            master_key=mk,
        )
    except PasswordRefused as refused:
        return await _page(
            request,
            token=token,
            error=str(refused),
            status=400,
            gate=gate,
        )
    await store.set_password_hash(encoded)
    # The choice made on the form: sign-in for every page (the default) or only for Settings.
    snapshot = await store.snapshot()
    await store.save(replace(snapshot, require_master_key_for_dashboard=gate != "this-computer"))
    resp = RedirectResponse(url="/settings/next-steps", status_code=303)
    await start_session(request, resp, mk, remember=False)
    return resp


__all__ = ["router"]
