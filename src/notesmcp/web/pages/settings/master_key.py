"""Master-key rotation routes under /settings/security/master-key."""

from __future__ import annotations

import logging
from typing import Annotated, Any

from veloce import APIRouter, Depends, RedirectResponse, Request

from notesmcp.aggregator import AggregatorService
from notesmcp.security.session import COOKIE_NAME
from notesmcp.services.settings import ENV_ROTATION_MESSAGE, RotationRefused, rotate_master_key
from notesmcp.web import state as app_state
from notesmcp.web.deps import get_aggregator
from notesmcp.web.pages.settings.security import _current_master_key, settings_error

logger = logging.getLogger(__name__)

_PAGE_REFUSALS = {
    "current_mismatch": ("Current master key did not match.", 401),
    "empty_or_unconfirmed": ("New master key empty or does not match confirmation.", 400),
    "identical": ("New master key is identical to the current one.", 400),
    "from_environment": (ENV_ROTATION_MESSAGE, 409),
}

router = APIRouter(tags=["settings", "master-key"])


@router.get("/settings/security/master-key")
async def master_key_get(request: Request) -> Any:
    mk_obj = app_state.master_key(request)
    return app_state.templates(request).TemplateResponse(
        "settings/master_key.html",
        {
            "request": request,
            "master_key_source": getattr(mk_obj, "source", "env"),
            "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            "error": None,
        },
    )


@router.post("/settings/security/master-key")
async def master_key_post(
    request: Request,
    svc: Annotated[AggregatorService, Depends(get_aggregator)],
) -> Any:
    templates = app_state.templates(request)
    store = svc.credential_store
    if store.is_locked:
        return settings_error(
            request,
            "Credential store is locked — cannot rotate master key.",
            status_code=400,
        )
    form = await request.form()
    current = (form.get("current") or "").strip()
    new_key = (form.get("new_key") or "").strip()
    confirm = (form.get("confirm") or "").strip()
    existing = _current_master_key(request)
    mk_obj = app_state.master_key(request)
    ctx = {
        "request": request,
        "master_key_source": getattr(mk_obj, "source", "env"),
        "master_key_path": str(getattr(mk_obj, "path", "") or ""),
        "error": None,
    }
    try:
        master_key = await rotate_master_key(
            store,
            existing=existing,
            current=current,
            new_key=new_key,
            confirm=confirm,
            source=str(getattr(mk_obj, "source", "file")),
        )
    except RotationRefused as refused:
        ctx["error"], status = _PAGE_REFUSALS[refused.kind]
        return templates.TemplateResponse("settings/master_key.html", ctx, status_code=status)
    except Exception as exc:
        logger.exception("master_key_rotation_failed")
        ctx["error"] = f"Rotation failed: {type(exc).__name__}: {exc}"
        return templates.TemplateResponse("settings/master_key.html", ctx, status_code=500)
    # The in-memory key changes so later logins use it, and its source stops being the banner's.
    app_state.set_master_key(request, master_key)
    # Invalidate every existing session: HMAC keying off the new value makes
    # the cookies fail verify(); also drop ours so we redirect to
    # /settings/login.
    resp = RedirectResponse(url="/settings/login?next=/settings/security", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp


__all__ = ["router"]
