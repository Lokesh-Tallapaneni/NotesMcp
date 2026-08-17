"""API-key mint/list/revoke routes under /settings/security/api-keys."""

from __future__ import annotations

from typing import Any

from veloce import APIRouter, RedirectResponse, Request

# Auth is enforced by SettingsAuthMiddleware (see settings/security.py) —
# every /settings/* path except /login and /logout requires a valid session
# cookie, and every state-changing method also requires the CSRF token.
router = APIRouter(tags=["settings", "api-keys"])


@router.get("/settings/security/api-keys")
async def api_keys_get(request: Request) -> Any:
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.security import api_keys as ak

    svc: AggregatorService = request.app.state.service
    keys = await ak.list_keys(svc.cache)
    return request.app.state.templates.TemplateResponse(
        "settings/api_keys.html",
        {"request": request, "keys": keys, "minted": None, "error": None},
    )


@router.post("/settings/security/api-keys")
async def api_keys_post(request: Request) -> Any:
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.security import api_keys as ak

    svc: AggregatorService = request.app.state.service
    templates = request.app.state.templates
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
    try:
        minted = await ak.mint(svc.cache, label=label)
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
async def api_keys_revoke_post(request: Request) -> Any:
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.security import api_keys as ak

    svc: AggregatorService = request.app.state.service
    prefix = request.path_params["prefix"]
    await ak.revoke(svc.cache, prefix=prefix)
    return RedirectResponse(url="/settings/security/api-keys", status_code=303)


__all__ = ["router"]
