"""MCP operations and HTTP endpoints registered via the unified registry.

Every module in this package contains one or more ``@operation``-decorated
functions. The registry auto-discovers them at import via
``notesmcp.registry.discovery.discover_all``.

Adding a new operation: create a function in the appropriate area module,
apply the decorator, write tests under ``tests/operations/<area>/``. No edit
to this ``__init__`` is required — discovery walks the package.

F23 public surface: only the serializers other layers legitimately reuse.
Everything else stays package-internal — outside code should not import
individual operation functions directly.
"""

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
