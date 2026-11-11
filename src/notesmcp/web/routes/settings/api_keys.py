"""API-key mint/list/revoke routes under /settings/security/api-keys."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from veloce import APIRouter, Depends, RedirectResponse, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.web import state as app_state
from notesmcp.web.deps import get_aggregator

# Auth is enforced by SettingsAuthMiddleware (see settings/security.py) —
# every /settings/* path except /login and /logout requires a valid session
# cookie, and every state-changing method also requires the CSRF token.
router = APIRouter(tags=["settings", "api-keys"])


@router.get("/settings/security/api-keys")
async def api_keys_get(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Any:
    from notesmcp.security import api_keys as ak

    keys = await ak.list_keys(svc.cache)
    return app_state.templates(request).TemplateResponse(
        "settings/api_keys.html",
        {"request": request, "keys": keys, "minted": None, "error": None},
    )


@router.post("/settings/security/api-keys")
async def api_keys_post(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Any:
    from notesmcp.security import api_keys as ak

    templates = app_state.templates(request)
    form = await request.form()
    label = (form.get("label") or "").strip()
    if not label:
        keys = await ak.list_keys(svc.cache)
        return templates.TemplateResponse(
            "settings/api_keys.html",
            {
                "request": request,
                "keys": keys,
                "minted": None,
                "error": "Label is required.",
            },
            status_code=400,
        )
    scope = str(form.get("scope") or "write")
    days_raw = str(form.get("expires_days") or "").strip()
    try:
        expires_at = datetime.now(UTC) + timedelta(days=int(days_raw)) if days_raw else None
        minted = await ak.mint(svc.cache, label=label, scope=scope, expires_at=expires_at)
    except ValueError as exc:
        keys = await ak.list_keys(svc.cache)
        return templates.TemplateResponse(
            "settings/api_keys.html",
            {"request": request, "keys": keys, "minted": None, "error": str(exc)},
            status_code=400,
        )
    keys = await ak.list_keys(svc.cache)
    return templates.TemplateResponse(
        "settings/api_keys.html",
        {"request": request, "keys": keys, "minted": minted, "error": None},
    )


@router.post("/settings/security/api-keys/{prefix}/revoke")
async def api_keys_revoke_post(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Any:
    from notesmcp.security import api_keys as ak

    prefix = request.path_params["prefix"]
    await ak.revoke(svc.cache, prefix=prefix)
    return RedirectResponse(url="/settings/security/api-keys", status_code=303)


__all__ = ["router"]
