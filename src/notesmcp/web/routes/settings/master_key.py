"""Master-key rotation routes under /settings/security/master-key."""

from __future__ import annotations

import logging
from typing import Any

from veloce import Jinja2Templates, RedirectResponse, Request, Response, Veloce

from notesmcp.security.session import COOKIE_NAME
from notesmcp.web.routes.settings.security import (
    _current_master_key,
    require_master_session,
)

logger = logging.getLogger(__name__)


def register(app: Veloce, templates: Jinja2Templates) -> None:
    """Mount /settings/security/master-key GET/POST on ``app``."""

    def _error(request: Request, msg: str, *, status_code: int = 400) -> Response:
        return templates.TemplateResponse(
            "settings/_error.html",
            {"request": request, "error": msg},
            status_code=status_code,
        )

    @require_master_session
    async def _master_key_get(request: Request) -> Any:
        mk_obj = getattr(request.app.state, "master_key", None)
        return templates.TemplateResponse(
            "settings/master_key.html",
            {
                "request": request,
                "master_key_source": getattr(mk_obj, "source", "env"),
                "master_key_path": str(getattr(mk_obj, "path", "") or ""),
                "error": None,
            },
        )

    @require_master_session
    async def _master_key_post(request: Request) -> Any:
        from notesmcp.aggregator.service import AggregatorService
        from notesmcp.credentials.master_key import MasterKey, rotate_to

        svc: AggregatorService = request.app.state.service
        store = svc.credential_store
        if store.is_locked:
            return _error(
                request,
                "Credential store is locked — cannot rotate master key.",
                status_code=400,
            )
        form = await request.form()
        current = (form.get("current") or "").strip()
        new_key = (form.get("new_key") or "").strip()
        confirm = (form.get("confirm") or "").strip()
        existing = _current_master_key(request)
        mk_obj = getattr(request.app.state, "master_key", None)
        ctx = {
            "request": request,
            "master_key_source": getattr(mk_obj, "source", "env"),
            "master_key_path": str(getattr(mk_obj, "path", "") or ""),
            "error": None,
        }
        if not existing or current != existing:
            ctx["error"] = "Current master key did not match."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=401)
        if not new_key or new_key != confirm:
            ctx["error"] = "New master key empty or does not match confirmation."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=400)
        if new_key == existing:
            ctx["error"] = "New master key is identical to the current one."
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=400)
        try:
            rotated = await store.rotate_master_key(new_key=new_key)
        except Exception as exc:
            logger.exception("master_key_rotation_failed")
            ctx["error"] = f"Rotation failed: {type(exc).__name__}: {exc}"
            return templates.TemplateResponse("settings/master_key.html", ctx, status_code=500)
        path = rotate_to(new_key=new_key)
        # Replace the in-memory MasterKey so subsequent logins use the new key and
        # downgrade the source to "file" (no longer the auto-generated banner).
        request.app.state.master_key = MasterKey(value=new_key, source="file", path=path)
        logger.info(
            "master_key_rotated_via_ui",
            extra={"path": str(path), "credentials_re_encrypted": rotated},
        )
        # Invalidate every existing session: HMAC keying off the new value
        # makes the cookies fail verify(); also drop ours so we redirect to
        # /settings/login.
        resp = RedirectResponse(url="/settings/login?next=/settings/security", status_code=303)
        resp.delete_cookie(COOKIE_NAME)
        return resp

    app.get("/settings/security/master-key")(_master_key_get)
    app.post("/settings/security/master-key")(_master_key_post)


__all__ = ["register"]
