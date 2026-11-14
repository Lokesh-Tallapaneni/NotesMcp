"""What the MCP server shows to agents: tool profiles and the documented error codes.

Every tool's schema and description is loaded into every agent session, so the full catalogue
(about 70 KB) is a real cost for sessions that only need to read and write notes. The
``NOTESMCP_MCP_TOOLSET`` setting picks how much to publish:

* ``full``   every tool (default, unchanged).
* ``core``   the ~20 tools an agent uses day to day.
* ``search`` three discovery tools (``search_tools`` / ``describe_tools`` / ``run_tools``) and
             nothing else; the agent looks up the rest on demand.
"""

from __future__ import annotations

from typing import Any, Final

from notesmcp.config import Settings
from notesmcp.core.errors import (
    AdapterError,
    BlockedByDependenciesError,
    ConflictError,
    CycleError,
    NotConfiguredError,
    NotFoundError,
    ReadOnlyError,
    ReviewNotAllowedError,
    ValidationError,
)

__all__ = ["CORE_TOOLS", "ERROR_CODES", "mcp_mount_options"]

CORE_TOOLS: Final[frozenset[str]] = frozenset(
    {
        "add_item",
        "update_item",
        "get_item",
        "find_items",
        "search",
        "complete_item",
        "snooze",
        "today",
        "agent_context",
        "get_item_relationships",
        "link_items",
        "manage_dependency",
        "list_projects",
        "list_tags",
        "sources",
        "agent_register",
        "agent_send",
        "agent_recv",
        "agent_ack",
    }
)

# One error shape everywhere: {"code", "message", "details"}. These are the codes and statuses.
# Domain errors carry their own code and status; the rest come from the web guards and the
# API-key gate.
ERROR_CODES: Final[dict[str, int]] = {
    **{
        cls.code: cls.status
        for cls in (
            NotFoundError,
            ValidationError,
            ConflictError,
            CycleError,
            BlockedByDependenciesError,
            AdapterError,
            ReadOnlyError,
            NotConfiguredError,
            ReviewNotAllowedError,
        )
    },
    "not_aggregator": 400,
    "unknown_source": 404,
    "insufficient_scope": 403,
    "csrf_blocked": 403,
    "no_api_keys": 401,
    "missing_api_key": 401,
    "invalid_api_key": 401,
}


def mcp_mount_options(settings: Settings) -> dict[str, Any]:
    """Keyword arguments for ``app.mount_mcp`` implementing the configured toolset."""
    if settings.mcp_toolset == "core":
        return {"tool_filter": lambda tool, principal: tool.name in CORE_TOOLS}
    if settings.mcp_toolset == "search":
        return {"tool_search": True}
    return {}
