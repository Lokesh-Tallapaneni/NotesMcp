"""Settings routes — package split mirroring templates/settings/ by area.

Sub-modules own one section each: login/security config (``security``), the
per-source card grid (``sources``), master-key rotation (``master_key``), and
API-key mint/revoke (``api_keys``). The package-level ``register`` wires them
all onto the Veloce app so callers still see a single entry point.
"""

from __future__ import annotations

from veloce import Jinja2Templates, Veloce

from notesmcp.web.routes.settings import api_keys, master_key, security, sources
from notesmcp.web.routes.settings.security import (
    _current_master_key,
    _safe_next_path,
    current_csrf_token,
    require_master_session,
)


def register(app: Veloce, templates: Jinja2Templates) -> None:
    """Mount every /settings route on ``app``."""
    security.register(app, templates)
    sources.register(app, templates)
    master_key.register(app, templates)
    api_keys.register(app, templates)


__all__ = [
    "_current_master_key",
    "_safe_next_path",
    "current_csrf_token",
    "register",
    "require_master_session",
]
