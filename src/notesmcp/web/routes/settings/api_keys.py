"""API-key mint/list/revoke routes under /settings/security/api-keys."""

from __future__ import annotations

from typing import Any

from veloce import Jinja2Templates, RedirectResponse, Request, Veloce

from notesmcp.web.routes.settings.security import require_master_session


def register(app: Veloce, templates: Jinja2Templates) -> None:
    """Mount /settings/security/api-keys routes on ``app``."""

    @require_master_session
    async def _api_keys_get(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
        keys = await ak.list_keys(svc.cache)
        return templates.TemplateResponse(
            "settings/api_keys.html",
            {"request": request, "keys": keys, "minted": None, "error": None},
        )

    @require_master_session
    async def _api_keys_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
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

    @require_master_session
    async def _api_keys_revoke_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.security import api_keys as ak

        svc: AggregatorService = request.app.state.service
        prefix = request.path_params["prefix"]
        await ak.revoke(svc.cache, prefix=prefix)
        return RedirectResponse(url="/settings/security/api-keys", status_code=303)

    app.get("/settings/security/api-keys")(_api_keys_get)
    app.post("/settings/security/api-keys")(_api_keys_post)
    app.post("/settings/security/api-keys/{prefix}/revoke")(_api_keys_revoke_post)


__all__ = ["register"]
