"""Unknown arguments are a validation error on MCP and REST, never silently dropped."""

from __future__ import annotations

import json

import pytest
from veloce import TestClient

from notesmcp.mcp_surface import ERROR_CODES
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call
from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


async def test_an_unknown_mcp_argument_is_refused_with_the_accepted_names() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="x", due_date="tomorrow")
    assert ctx.value.code == "validation"
    assert "due_date" in ctx.value.message and "is_task" in ctx.value.message


async def test_known_mcp_arguments_still_work() -> None:
    server = await make_server(await make_service())
    out = await mcp_call(server, "create_item", title="x", is_task=True)
    assert out["is_task"] is True


async def test_an_unknown_argument_on_a_read_tool_is_refused() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "find_items", tag=["work"], limit=5)
    assert ctx.value.code == "validation"


async def test_the_refusal_is_the_error_shape_json() -> None:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "create_item", "arguments": {"title": "x", "urgency": 1}},
        }
    )
    payload = json.loads(resp["result"]["content"][0]["text"])
    assert resp["result"]["isError"] is True
    assert set(payload) == {"code", "message", "details"}
    assert payload["details"]["field"] == "urgency"


def test_an_unknown_rest_body_key_is_a_422(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": "x", "due_date": "tomorrow"}, headers=H)
    assert r.status_code == 422 and r.json()["code"] == "validation"


def test_a_known_rest_body_still_works(client: TestClient) -> None:  # noqa: F811
    r = client.post("/api/v1/items", json={"title": "x", "is_task": True}, headers=H)
    assert r.status_code == 201 and r.json()["is_task"] is True


def test_held_by_rule_and_already_reviewed_are_documented_codes() -> None:
    assert ERROR_CODES["held_by_rule"] == 403
    assert ERROR_CODES["already_reviewed"] == 409


async def test_a_missing_required_mcp_argument_is_the_error_shape() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item")
    assert ctx.value.code == "validation" and "item_id" in ctx.value.message


async def test_add_item_takes_a_due_date() -> None:
    server = await make_server(await make_service())
    out = await mcp_call(server, "create_item", title="x", is_task=True, due="2030-01-02")
    assert out["due_at"].startswith("2030-01-02")


async def test_add_item_refuses_an_unreadable_due_date() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="x", due="whenever-ish")
    assert ctx.value.code == "validation"
