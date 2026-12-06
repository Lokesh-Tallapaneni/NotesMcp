"""expected_updated_at guards every item write, and a stale one carries the current value."""

from __future__ import annotations

import json
from typing import Any

import pytest
from veloce.contrib.mcp.server import MCPServer

from tests.mcp_server._helpers import make_server, make_service, mcp_call


async def _raw(server: MCPServer, tool: str, **arguments: Any) -> tuple[bool, dict[str, Any]]:
    resp = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result = resp["result"]
    return bool(result.get("isError")), json.loads(result["content"][0]["text"])


async def _stale_item(server: MCPServer) -> tuple[str, str, str]:
    """An item id, the updated_at a caller read, and the newer updated_at after another edit."""
    item = await mcp_call(server, "add_item", title="t", is_task=True)
    edited = await mcp_call(server, "update_item", item_id=item["id"], title="t2")
    assert edited["updated_at"] != item["updated_at"]
    return item["id"], item["updated_at"], edited["updated_at"]


CALLS: list[tuple[str, dict[str, Any]]] = [
    ("update_item", {"done": True}),
    ("update_item", {"done": False}),
    ("update_item", {"snoozed_until": "2099-01-01"}),
    ("update_item", {"snoozed_until": ""}),
]


@pytest.mark.parametrize(
    ("tool", "extra"), CALLS, ids=[f"{t}-{i}" for i, (t, _) in enumerate(CALLS)]
)
async def test_a_stale_write_is_a_409_with_the_current_value(
    tool: str, extra: dict[str, Any]
) -> None:
    server = await make_server(await make_service())
    item_id, old, current = await _stale_item(server)
    is_error, payload = await _raw(server, tool, item_id=item_id, expected_updated_at=old, **extra)
    assert is_error and payload["code"] == "stale_write"
    assert payload["details"]["current_updated_at"] == current


@pytest.mark.parametrize(
    ("tool", "extra"), CALLS, ids=[f"{t}-{i}" for i, (t, _) in enumerate(CALLS)]
)
async def test_a_fresh_write_goes_through(tool: str, extra: dict[str, Any]) -> None:
    server = await make_server(await make_service())
    item_id, _, current = await _stale_item(server)
    is_error, payload = await _raw(
        server, tool, item_id=item_id, expected_updated_at=current, **extra
    )
    assert not is_error, payload


async def test_a_stale_dependency_change_is_refused() -> None:
    server = await make_server(await make_service())
    blocker = await mcp_call(server, "add_item", title="b", is_task=True)
    item_id, old, current = await _stale_item(server)
    is_error, payload = await _raw(
        server,
        "manage_dependency",
        action="add",
        blocker_id=blocker["id"],
        blocked_id=item_id,
        expected_updated_at=old,
    )
    assert is_error and payload["details"]["current_updated_at"] == current
    is_error, _ = await _raw(
        server,
        "manage_dependency",
        action="add",
        blocker_id=blocker["id"],
        blocked_id=item_id,
        expected_updated_at=current,
    )
    assert not is_error


async def test_update_item_conflict_carries_the_current_value() -> None:
    server = await make_server(await make_service())
    item_id, old, current = await _stale_item(server)
    is_error, payload = await _raw(
        server, "update_item", item_id=item_id, add_tags=["x"], expected_updated_at=old
    )
    assert is_error and payload["details"] == {
        "item_id": item_id,
        "current_updated_at": current,
    }


@pytest.mark.parametrize("tool", ["add_comment", "update_item"])
async def test_remote_write_tools_take_expected_updated_at(tool: str) -> None:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    schemas = {t["name"]: t["inputSchema"] for t in resp["result"]["tools"]}
    assert "expected_updated_at" in schemas[tool]["properties"]


async def test_the_remote_field_tools_are_gone_and_update_item_takes_their_fields() -> None:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    schemas = {t["name"]: t["inputSchema"] for t in resp["result"]["tools"]}
    assert not {"set_assignee", "set_remote_status", "manage_label"} & set(schemas)
    assert {"assignee", "status", "add_labels", "remove_labels"} <= set(
        schemas["update_item"]["properties"]
    )


async def test_a_stale_local_assignee_is_a_409_with_the_current_value() -> None:
    server = await make_server(await make_service())
    item_id, old, current = await _stale_item(server)
    is_error, payload = await _raw(
        server, "update_item", item_id=item_id, assignee="bob", expected_updated_at=old
    )
    assert is_error and payload["code"] == "stale_write"
    assert payload["details"]["current_updated_at"] == current
