"""JSON API, one module per domain, mounted once under its prefix.

Modules declare paths relative to the prefix. ``routers`` (default: ``router``) are the public
API under ``API_PREFIX``; routes marked ``expose_as_mcp_tool=True`` are also MCP tools.
``ui_routers`` are the page read models under ``UI_PREFIX``, read only by the web pages and the
Android app. Adding a domain: create the module with ``router = APIRouter()`` and add it to
``DOMAINS`` below.
"""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.core.paths import API_PREFIX, UI_PREFIX
from notesmcp.web.api import (
    agent_rules,
    agents,
    archive,
    attachments,
    bulk,
    dates,
    dependencies,
    events,
    export,
    graph,
    inbox,
    items,
    links,
    media,
    nav,
    palette,
    project_updates,
    projects,
    queries,
    record_history,
    records,
    remote,
    saved_views,
    sources,
    tags,
    tasks,
    today,
)

DOMAINS = (
    agent_rules,
    agents,
    archive,
    attachments,
    bulk,
    dates,
    dependencies,
    events,
    export,
    graph,
    inbox,
    items,
    links,
    media,
    nav,
    palette,
    project_updates,
    projects,
    queries,
    record_history,
    records,
    remote,
    saved_views,
    sources,
    tags,
    tasks,
    today,
)

router = APIRouter()
for _module in DOMAINS:
    for _router in getattr(_module, "routers", (_module.router,)):
        router.include_router(_router, prefix=API_PREFIX)
    for _router in getattr(_module, "ui_routers", ()):
        router.include_router(_router, prefix=UI_PREFIX)

__all__ = ["API_PREFIX", "DOMAINS", "UI_PREFIX", "router"]
