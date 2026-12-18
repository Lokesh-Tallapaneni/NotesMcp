"""The annotations every MCP tool advertises, pinned, and the reviewed target state.

UPDATE_TOOL_ANNOTATIONS=1 rewrites tool_annotations.snapshot.json from the live tools/list.
A hint a tool does not send is stored as null.
"""

from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from tests.mcp_server._helpers import make_server, make_service

SNAPSHOT = Path(__file__).with_name("tool_annotations.snapshot.json")
HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")

# registry-architecture-plan.md, section 3.4.
DESTRUCTIVE = (
    "delete_tag",
    "delete_link",
    "delete_dependency",
    "archive_project",
    "unlink_record",
    "bulk_update_items",
    "write_record",
)
READ_ONLY = ("find_records",)
# Tools that reach a provider: find_items text search asks providers live, get_agent_context
# starts stale syncs, get_source(live=true) pings the provider. get_health only reads cached
# state, so it stays closed-world.
OPEN_WORLD = (
    "sync_sources",
    "import_item",
    "create_comment",
    "find_items",
    "get_agent_context",
    "get_source",
)
CLOSED_WORLD = ("list_sources",)


@pytest.fixture
async def annotations() -> AsyncIterator[dict[str, dict[str, Any]]]:
    svc = await make_service()
    server = await make_server(svc)
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    yield {
        tool["name"]: {hint: (tool.get("annotations") or {}).get(hint) for hint in HINTS}
        for tool in sorted(resp["result"]["tools"], key=lambda t: t["name"])
    }
    await svc.cache.close()


def test_the_reviewed_tools_exist(annotations: dict[str, dict[str, Any]]) -> None:
    assert set(DESTRUCTIVE + READ_ONLY + OPEN_WORLD) <= set(annotations)


def test_tool_annotations_match_the_snapshot(annotations: dict[str, dict[str, Any]]) -> None:
    if os.environ.get("UPDATE_TOOL_ANNOTATIONS") == "1":
        SNAPSHOT.write_text(
            json.dumps(annotations, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    assert annotations == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_tools_advertise_the_reviewed_hints(annotations: dict[str, dict[str, Any]]) -> None:
    wrong = [f"{t}: openWorldHint" for t in CLOSED_WORLD if annotations[t]["openWorldHint"]]
    wrong += [
        f"{t}: destructiveHint"
        for t in DESTRUCTIVE
        if annotations[t]["destructiveHint"] is not True
    ]
    wrong += [
        f"{t}: read-only hints"
        for t in READ_ONLY
        if (annotations[t]["readOnlyHint"], annotations[t]["destructiveHint"]) != (True, False)
        or annotations[t]["idempotentHint"] is not True
    ]
    wrong += [
        f"{t}: openWorldHint" for t in OPEN_WORLD if annotations[t]["openWorldHint"] is not True
    ]
    assert wrong == []
