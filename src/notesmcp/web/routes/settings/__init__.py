"""Settings routes — APIRouter-per-area package.

Each sub-module exposes a module-level ``router`` (``veloce.APIRouter``);
this ``__init__`` re-exports them so ``web/app.py`` mounts them with a
single ``app.include_router(router)`` per area. Handlers are ordinary
module-level functions — no closures over ``app``/``templates``, so they
introspect and test in isolation.
"""

from __future__ import annotations

from veloce import APIRouter, Veloce

from notesmcp.web.routes.settings import api_keys, master_key, security, sources
from notesmcp.web.routes.settings.security import (
    _current_master_key,
    _safe_next_path,
    current_csrf_token,
    require_master_session,
)

# Composite router: mounting this on the app pulls in every /settings surface
# in one call. Templates + service state live on ``request.app.state`` and
# are read at handler-invocation time.
router = APIRouter(tags=["settings"])
router.include_router(security.router)
router.include_router(sources.router)
router.include_router(master_key.router)
router.include_router(api_keys.router)


def register(app: Veloce) -> None:
    """Back-compat entry point — ``app.include_router(router)`` is preferred."""
    app.include_router(router)


__all__ = [
    "_current_master_key",
    "_safe_next_path",
    "current_csrf_token",
    "register",
    "require_master_session",
    "router",
]
