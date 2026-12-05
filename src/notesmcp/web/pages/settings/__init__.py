"""Settings routes — APIRouter-per-area package.

Auth is enforced by ``SettingsAuthMiddleware`` (``notesmcp.security.settings_auth``), not
by a per-handler decorator: every ``/settings/*`` path except ``/login``
and ``/logout`` requires a valid session cookie, and every state-changing
method also requires the CSRF token.

Each sub-module exposes a module-level ``router`` (``veloce.APIRouter``);
this ``__init__`` composes them into one router so ``web/app.py`` mounts
the whole surface with ``app.include_router(routes_settings.router)``.
"""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.web.pages import setup
from notesmcp.web.pages.settings import api_keys, master_key, security, sources
from notesmcp.web.pages.settings.security import _safe_next_path, settings_error

router = APIRouter(tags=["settings"])
router.include_router(security.router)
router.include_router(sources.router)
router.include_router(setup.router)
router.include_router(master_key.router)
router.include_router(api_keys.router)


__all__ = ["_safe_next_path", "router", "settings_error"]
