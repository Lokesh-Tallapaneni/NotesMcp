"""Deprecation shim — serializers now live in ``operations.serialization`` (F22).

Placing them under ``operations/`` puts the module next to its 10-of-11
consumers and closes the last package import cycle (the old placement at
the package root imported ``mcp_server.dates`` to make the docstring's
anti-circularity claim untrue). Existing importers keep working via this
re-export for one release.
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
