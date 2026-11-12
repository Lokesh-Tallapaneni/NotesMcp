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
    agent_messaging,
    agent_rules,
    archive,
    attachments,
    backends,
    bulk,
    dates,
    dependencies,
    events,
    export,
    inbox,
    items,
    links,
    palette,
    pins,
    priorities,
    project_updates,
    projects,
    queries,
    remote,
    saved_views,
    sources,
    state,
    tags,
    v3_pages,
    webhooks,
)

router = APIRouter()


@router.get("/")
async def root() -> RedirectResponse:
    """Landing page — 307 to /today (the daily-triage console)."""
    return RedirectResponse("/today", status_code=307)


# HTML + streaming surfaces (public-facing pages, dashboard, SSE, webhooks).
router.include_router(events.router)
router.include_router(webhooks.router)
router.include_router(palette.router)
router.include_router(inbox.router)
router.include_router(v3_pages.router)

# JSON + MCP tool surfaces (formerly ``notesmcp.operations.*``). Every route
# here is HTTP; routes decorated ``expose_as_mcp_tool=True`` are also MCP
# tools when the transport is mounted by the entry point.
router.include_router(items.router)
router.include_router(agent_rules.router)
router.include_router(archive.router)
router.include_router(attachments.router)
router.include_router(pins.router)
router.include_router(priorities.router)
router.include_router(saved_views.router)
router.include_router(project_updates.router)
router.include_router(dates.router)
router.include_router(export.router)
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


__all__ = ["router"]
