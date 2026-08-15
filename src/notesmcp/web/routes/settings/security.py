"""Settings login/logout, security config, and shared session helpers.

Owns the module-level primitives every other settings sub-module depends on:
the ``require_master_session`` decorator, the ``_current_master_key`` resolver,
and the ``_safe_next_path`` open-redirect guard.
"""

from __future__ import annotations

import hmac
import logging
import os
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any
from urllib.parse import quote

from veloce import Jinja2Templates, RedirectResponse, Request, Response, Veloce

from notesmcp.security.session import COOKIE_NAME, issue, verify

logger = logging.getLogger(__name__)


def _safe_next_path(raw: Any, *, default: str = "/settings") -> str:
    """Constrain a ``next`` redirect target to local paths.

    Rejects anything that could route the browser off-site after login:
    schemes, protocol-relative URLs (``//evil``), backslash splits Windows
    treats as ``/``, and CR/LF that could split the response. Returns
    ``default`` for anything that fails the check.
    """
    if not isinstance(raw, str):
        return default
    candidate = raw.strip()
    if not candidate.startswith("/"):
        return default
    if candidate.startswith("//") or candidate.startswith("/\\"):
        return default
    # CR/LF/NUL split the HTTP response; U+2028/U+2029 are JS line terminators
    # some contexts treat the same way. Reject defensively.
    if any(c in candidate for c in ("\r", "\n", "\x00", "\u2028", "\u2029")):
        return default
    return candidate


def _current_master_key(request: Request) -> str:
    """Resolve the active master key from app.state, falling back to env."""
    mk_obj = getattr(request.app.state, "master_key", None)
    if mk_obj is not None and getattr(mk_obj, "value", None):
        return str(mk_obj.value)
    return os.environ.get("NOTESMCP_MASTER_KEY", "")


def require_master_session(
    handler: Callable[..., Awaitable[Any]],
) -> Callable[..., Awaitable[Any]]:
    """Redirect to /settings/login if no valid session cookie is present."""

    @wraps(handler)
    async def wrapped(request: Request, *args: Any, **kwargs: Any) -> Any:
        mk = _current_master_key(request)
        cookie = request.cookies.get(COOKIE_NAME)
        if not verify(cookie, master_key=mk):
            return RedirectResponse(
                url=f"/settings/login?next={quote(str(request.url.path))}",
                status_code=303,
            )
        return await handler(request, *args, **kwargs)

    return wrapped


def register(app: Veloce, templates: Jinja2Templates) -> None:
    """Mount login/logout and /settings/security routes on ``app``."""

    def _error(request: Request, msg: str, *, status_code: int = 400) -> Response:
        return templates.TemplateResponse(
            "settings/_error.html",
            {"request": request, "error": msg},
            status_code=status_code,
        )

    @app.get("/settings/login")
    async def _login_get(request: Request) -> Any:
        next_path = _safe_next_path(request.query_params.get("next"))
        return templates.TemplateResponse(
            "settings/login.html",
            {"request": request, "next_path": next_path, "error": None},
        )

    @app.post("/settings/login")
    async def _login_post(request: Request) -> Any:
        form = await request.form()
        attempted = form.get("passphrase", "")
        next_path = _safe_next_path(form.get("next"))
        mk = _current_master_key(request)
        # Constant-time compare — even a personal deploy shouldn't leak
        # per-character timing on the passphrase field.
        if not mk or not hmac.compare_digest(
            (attempted or "").encode("utf-8"),
            (mk or "").encode("utf-8"),
        ):
            return templates.TemplateResponse(
                "settings/login.html",
                {"request": request, "next_path": next_path, "error": "Invalid passphrase."},
                status_code=401,
            )
        resp = RedirectResponse(url=next_path, status_code=303)
        resp.set_cookie(
            COOKIE_NAME,
            issue(master_key=mk),
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
            max_age=24 * 3600,
        )
        return resp

    @app.post("/settings/logout")
    async def _logout_post(request: Request) -> Any:
        resp = RedirectResponse(url="/dashboard", status_code=303)
        resp.delete_cookie(COOKIE_NAME)
        return resp

    @require_master_session
    async def _security_get(request: Request) -> Any:
        store = getattr(request.app.state, "app_settings_store", None)
        if store is None:
            return _error(request, "Access control unavailable in this configuration.")
        cfg = await store.snapshot()
        return templates.TemplateResponse(
            "settings/security.html",
            {"request": request, "cfg": cfg},
        )

    @require_master_session
    async def _security_post(request: Request) -> Any:
        from notesmcp.security.settings_store import AppSettings

        store = getattr(request.app.state, "app_settings_store", None)
        if store is None:
            return _error(request, "Access control unavailable in this configuration.")
        form = await request.form()
        origins = tuple(
            line.strip()
            for line in (form.get("allowed_origins") or "").splitlines()
            if line.strip()
        )
        ips = tuple(
            line.strip() for line in (form.get("allowed_ips") or "").splitlines() if line.strip()
        )
        cfg = AppSettings(
            allowed_origins=origins,
            allowed_ips=ips,
            require_master_key_for_dashboard=form.get("require_master_key_for_dashboard") == "on",
            trust_proxy_headers=form.get("trust_proxy_headers") == "on",
        )
        await store.save(cfg)
        return RedirectResponse(url="/settings/security", status_code=303)

    app.get("/settings/security")(_security_get)
    app.post("/settings/security")(_security_post)


__all__ = [
    "_current_master_key",
    "_safe_next_path",
    "register",
    "require_master_session",
]
