"""Web + API + MCP composite router.

One place to compose every ``APIRouter`` in the ``web/routes`` package. The
router this module exports is what ``create_app`` mounts on the Veloce
instance; routes tagged ``expose_as_mcp_tool=True`` become MCP tools when
``app.mount_mcp()`` runs.

Adding a new resource: create the module here, register ``router = APIRouter()``
on it, and add one ``router.include_router(<mod>.router)`` line below.
"""

from __future__ import annotations

from veloce import APIRouter, RedirectResponse

from notesmcp.web.routes import (
    activity,
    agent_messaging,
    agents,
    backends,
    bulk,
    console,
    dashboard,
    dependencies,
    events,
    items,
    links,
    projects,
    projects_page,
    queries,
    relationship_pages,
    remote,
    sources,
    sources_page,
    state,
    tags,
    tags_page,
    v3_pages,
    webhooks,
)

# Re-exports for callers (and tests) that reach for module-level state by
# its historical location. New code should import from the owning module.
from notesmcp.web.routes.events import _BG_CONCURRENCY, SSE_HEARTBEAT_SECS, _spawn_bg
from notesmcp.web.routes.sources import _AZURE_ATTACHMENT_QS_WHITELIST, _sniff_image_type
from notesmcp.web.routes.webhooks import (
    _WEBHOOK_DELIVERY_CAP,
    _WEBHOOK_DELIVERY_SEEN,
    WEBHOOK_MAX_BODY_BYTES,
)

router = APIRouter()


@router.get("/")
async def root() -> RedirectResponse:
    """Landing page — 307 to /today (the daily-triage console)."""
    return RedirectResponse("/today", status_code=307)


# HTML + streaming surfaces (public-facing pages, dashboard, SSE, webhooks).
router.include_router(events.router)
router.include_router(dashboard.router)
router.include_router(webhooks.router)
router.include_router(console.router)
router.include_router(agents.router)
router.include_router(activity.router)
router.include_router(projects_page.router)
router.include_router(tags_page.router)
router.include_router(v3_pages.router)
router.include_router(relationship_pages.router)
router.include_router(sources_page.router)

# JSON + MCP tool surfaces (formerly ``notesmcp.operations.*``). Every route
# here is HTTP; routes decorated ``expose_as_mcp_tool=True`` are also MCP
# tools when the transport is mounted by the entry point.
router.include_router(items.router)
router.include_router(sources.router)
router.include_router(backends.router)
router.include_router(agent_messaging.router)
router.include_router(bulk.router)
router.include_router(dependencies.router)
router.include_router(links.router)
router.include_router(projects.router)
router.include_router(queries.router)
router.include_router(remote.router)
router.include_router(state.router)
router.include_router(tags.router)


__all__ = [
    "SSE_HEARTBEAT_SECS",
    "WEBHOOK_MAX_BODY_BYTES",
    "_AZURE_ATTACHMENT_QS_WHITELIST",
    "_BG_CONCURRENCY",
    "_WEBHOOK_DELIVERY_CAP",
    "_WEBHOOK_DELIVERY_SEEN",
    "_sniff_image_type",
    "_spawn_bg",
    "router",
]
