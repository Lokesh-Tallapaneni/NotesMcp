"""MCP operations and HTTP endpoints.

Each sub-module exposes a module-level ``router`` (``veloce.APIRouter``);
this ``__init__`` composes them into ONE ``router`` that ``create_app`` mounts
via ``app.include_router``. Dual-exposure (HTTP + MCP tool) is native to
Veloce — every route decorator that carries ``expose_as_mcp_tool=True`` is
a tool; every route is an HTTP endpoint.

Adding a new operation:
1. Add a handler to the appropriate sub-module with ``@router.<method>(path,
   expose_as_mcp_tool=True, mcp_description="...")``.
2. If the whole surface for a new area needs a new file, create the module
   and add one ``router.include_router(<new_module>.router)`` line below.

Serializers are re-exported for use by web routes that render HTML from the
same domain objects.
"""

from __future__ import annotations

from veloce import APIRouter

from notesmcp.operations import (
    agent_messaging,
    backends,
    bulk,
    dependencies,
    items,
    links,
    projects,
    queries,
    remote,
    sources,
    state,
    tags,
)
from notesmcp.operations.serialization import (
    item_query_from_request,
    serialize_agent_context,
    serialize_bulk_result,
    serialize_item,
    serialize_project,
    serialize_source_card,
    serialize_source_status,
    serialize_sync_result,
)

# Composite router that bundles every operation surface. One
# ``app.include_router(router)`` at boot mounts all 61 handlers on both
# HTTP and (for the tool-tagged ones) MCP.
router = APIRouter()
router.include_router(agent_messaging.router)
router.include_router(backends.router)
router.include_router(bulk.router)
router.include_router(dependencies.router)
router.include_router(items.router)
router.include_router(links.router)
router.include_router(projects.router)
router.include_router(queries.router)
router.include_router(remote.router)
router.include_router(sources.router)
router.include_router(state.router)
router.include_router(tags.router)


__all__ = [
    "item_query_from_request",
    "router",
    "serialize_agent_context",
    "serialize_bulk_result",
    "serialize_item",
    "serialize_project",
    "serialize_source_card",
    "serialize_source_status",
    "serialize_sync_result",
]
