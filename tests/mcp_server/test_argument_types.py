"""A wrong-typed MCP argument is refused in the same ``{code, message, details}`` shape as REST."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.mcp_server._helpers import make_server, make_service, mcp_call

# One wrong-typed argument per tool family: (tool, arguments, the argument named in the error).
WRONG = [
    ("find_items", {"limit": "many"}, "limit"),
    ("create_item", {"title": "a", "tags": "home"}, "tags"),
    ("create_project", {"name": ["Home"]}, "name"),
    ("bulk_update_items", {"action": "pin", "ids": "abc"}, "ids"),
    ("send_message", {"to_prefix": "x", "body": {"text": "hi"}}, "body"),
    ("find_records", {"project_id": "p", "type_name": "T", "limit": "ten"}, "limit"),
    ("bulk_update_items", {"action": "explode", "ids": ["a"]}, "action"),
]


async def _call(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    server = await make_server(await make_service())
    response = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result: dict[str, Any] = response["result"]
    return result


@pytest.mark.parametrize(("tool", "arguments", "field"), WRONG)
async def test_a_wrong_type_answers_the_validation_shape(
    tool: str, arguments: dict[str, Any], field: str
) -> None:
    result = await _call(tool, arguments)
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    assert payload["code"] == "validation"
    assert payload["details"]["field"] == field
    assert payload["message"].startswith(f"{field}: ")
    assert field not in payload["details"]["reason"], payload["details"]["reason"]
    assert {"field", "reason"} <= payload["details"]["errors"][0].keys()


async def test_every_wrong_argument_is_named_at_once() -> None:
    result = await _call("find_items", {"limit": "many", "tags": 5})
    payload = json.loads(result["content"][0]["text"])
    assert {e["field"] for e in payload["details"]["errors"]} == {"limit", "tags"}
    assert "(and 1 more)" in payload["message"]


async def test_a_value_of_the_right_kind_still_passes() -> None:
    server = await make_server(await make_service())
    found = await mcp_call(server, "find_items", limit=5)
    assert found["limit"] == 5
    made = await mcp_call(server, "create_item", title="a", tags=["home"])
    assert made["title"] == "a"
