"""Settings routes — APIRouter-per-area package.

Auth is enforced by ``SettingsAuthMiddleware`` (see ``security.py``), not
by a per-handler decorator: every ``/settings/*`` path except ``/login``
and ``/logout`` requires a valid session cookie, and every state-changing
method also requires the CSRF token.

Each sub-module exposes a module-level ``router`` (``veloce.APIRouter``);
this ``__init__`` composes them into one router so ``web/app.py`` mounts
the whole surface with ``app.include_router(routes_settings.router)``.
"""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.web.routes.settings import api, api_keys, master_key, security, sources
from notesmcp.web.routes.settings.security import (
    _LOGIN_BACKOFF_CAP_SECS,
    _LOGIN_FAILURES,
    SettingsAuthMiddleware,
    _current_master_key,
    _login_clear,
    _login_is_loopback,
    _login_record_failure,
    _login_retry_after,
    _safe_next_path,
    current_csrf_token,
    settings_error,
)
from notesmcp.web.routes.settings.sources import trial_health_check

router = APIRouter(tags=["settings"])
router.include_router(security.router)
router.include_router(sources.router)
router.include_router(master_key.router)
router.include_router(api_keys.router)
router.include_router(api.router)


__all__ = [
    "_LOGIN_BACKOFF_CAP_SECS",
    "_LOGIN_FAILURES",
    "SettingsAuthMiddleware",
    "_current_master_key",
    "_login_clear",
    "_login_is_loopback",
    "_login_record_failure",
    "_login_retry_after",
    "_safe_next_path",
    "current_csrf_token",
    "router",
    "settings_error",
    "trial_health_check",
]
