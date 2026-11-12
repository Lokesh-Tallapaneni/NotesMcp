"""JSON API, one module per domain, mounted once under the API prefix.

Modules declare paths relative to ``API_PREFIX``; routes marked ``expose_as_mcp_tool=True``
are also MCP tools. Adding a domain: create the module with ``router = APIRouter()`` and add it
to ``DOMAINS`` below.
"""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.web.api import (
    agent_rules,
    agents,
    archive,
    attachments,
    backends,
    bulk,
    dates,
    dependencies,
    events,
    export,
    graph,
    inbox,
    items,
    links,
    nav,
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
    tasks,
    today,
)

API_PREFIX = "/api"

DOMAINS = (
    agent_rules,
    agents,
    archive,
    attachments,
    backends,
    bulk,
    dates,
    dependencies,
    events,
    export,
    graph,
    inbox,
    items,
    links,
    nav,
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
    tasks,
    today,
)

router = APIRouter()
for _module in DOMAINS:
    router.include_router(_module.router, prefix=API_PREFIX)

__all__ = ["API_PREFIX", "DOMAINS", "router"]
