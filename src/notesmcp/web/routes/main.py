"""Web route dispatcher — mounts each per-resource sub-module.

The 10 dual-exposed item/link operations moved to ``notesmcp.operations.*``
and are now wired by ``notesmcp.registry.mount_all``. This module owns
only the root redirect and the sub-module fan-out; per-area handlers,
helpers, and constants live in their sibling modules.
"""

from __future__ import annotations

from veloce import RedirectResponse, Veloce

from notesmcp.web.routes import console as routes_console
from notesmcp.web.routes import dashboard as routes_dashboard
from notesmcp.web.routes import events as routes_events
from notesmcp.web.routes import items as routes_items
from notesmcp.web.routes import sources as routes_sources
from notesmcp.web.routes import webhooks as routes_webhooks

# Re-exports for callers (and tests) that reach for module-level state by
# its historical location. New code should import from the owning module.
from notesmcp.web.routes.events import _BG_CONCURRENCY, SSE_HEARTBEAT_SECS, _spawn_bg
from notesmcp.web.routes.sources import _AZURE_ATTACHMENT_QS_WHITELIST, _sniff_image_type
from notesmcp.web.routes.webhooks import (
    _WEBHOOK_DELIVERY_CAP,
    _WEBHOOK_DELIVERY_SEEN,
    WEBHOOK_MAX_BODY_BYTES,
)


def register(app: Veloce) -> None:
    """Mount the dashboard pages and the remaining (non-MCP) API routes on ``app``."""

    @app.get("/")
    async def _root() -> RedirectResponse:
        return RedirectResponse("/today", status_code=307)

    routes_events.register(app)
    routes_dashboard.register(app)
    routes_sources.register(app)
    routes_webhooks.register(app)
    routes_items.register(app)
    routes_console.register(app)


__all__ = [
    "SSE_HEARTBEAT_SECS",
    "WEBHOOK_MAX_BODY_BYTES",
    "_AZURE_ATTACHMENT_QS_WHITELIST",
    "_BG_CONCURRENCY",
    "_WEBHOOK_DELIVERY_CAP",
    "_WEBHOOK_DELIVERY_SEEN",
    "_sniff_image_type",
    "_spawn_bg",
    "register",
]
