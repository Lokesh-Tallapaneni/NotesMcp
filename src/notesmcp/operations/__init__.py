"""Serialization helpers shared by JSON/MCP routes and the compat shim.

The router modules that used to live here (agent_messaging, backends,
bulk, dependencies, items, links, projects, queries, remote, sources,
state, tags) moved to ``notesmcp.web.routes.*`` — one place for every
HTTP + MCP handler. What stays is ``serialization.py``: item / project /
source / bulk / sync payload shapers imported by the moved routes and
by ``notesmcp/serialization.py``.
"""

from __future__ import annotations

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

__all__ = [
    "item_query_from_request",
    "serialize_agent_context",
    "serialize_bulk_result",
    "serialize_item",
    "serialize_project",
    "serialize_source_card",
    "serialize_source_status",
    "serialize_sync_result",
]
