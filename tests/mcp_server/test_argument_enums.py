"""A closed set of values is published as an ``enum`` and a range as bounds, not as prose."""

from __future__ import annotations

import json
from typing import Any, get_args

import pytest

from notesmcp.core.models import BLOCKS, LinkType, LinkTypeName
from tests.mcp_server._helpers import make_server, make_service

CLOSED = {
    ("find_items", "order_by"): {"created", "updated", "due", "title"},
    ("find_items", "order"): {"asc", "desc"},
    ("search_items", "remote"): {"auto", "off", "always"},
    ("search_items", "sort"): {"best", "updated", "due"},
    ("get_agent_context", "bucket"): {
        "overdue",
        "due_today",
        "snoozed_waking_today",
        "recently_done",
        "planned_today",
    },
    ("get_review", "bucket"): {"created", "completed", "still_open", "stale"},
    ("summarize_items", "group_by"): {
        "source",
        "project",
        "status",
        "assignee",
        "tag",
        "due_week",
        "created_month",
        "created_day",
        "done_week",
        "done_day",
    },
    ("create_item", "priority"): {"urgent", "high", "medium", "low"},
    ("update_item", "priority"): {"urgent", "high", "medium", "low"},
    ("bulk_update_items", "priority"): {"urgent", "high", "medium", "low"},
    # A link type, or blocks: a dependency.
    ("create_link", "link_type"): {t.value for t in LinkType} | {BLOCKS},
    ("delete_link", "link_type"): {t.value for t in LinkType} | {BLOCKS},
}


def _enum(schema: Any) -> set[str]:
    """Every enum value anywhere in a property schema (through anyOf and array items)."""
    if isinstance(schema, dict):
        found = set(schema.get("enum", ()))
        if "const" in schema:
            found.add(schema["const"])
        return found.union(*(_enum(v) for k, v in schema.items() if k != "enum"))
    if isinstance(schema, list):
        return set().union(*(_enum(v) for v in schema))
    return set()


async def _properties() -> dict[str, dict[str, Any]]:
    server = await make_server(await make_service())
    resp = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    return {t["name"]: t["inputSchema"]["properties"] for t in resp["result"]["tools"]}


async def test_every_closed_set_is_an_enum() -> None:
    properties = await _properties()
    wrong = {
        f"{tool}.{name}": sorted(_enum(properties[tool][name]))
        for (tool, name), values in CLOSED.items()
        if _enum(properties[tool][name]) != values
    }
    assert wrong == {}


async def test_the_wait_is_bounded_in_the_schema() -> None:
    wait = (await _properties())["receive_messages"]["wait_secs"]
    assert (wait["minimum"], wait["maximum"]) == (0, 60)


def test_the_link_type_names_match_the_link_types() -> None:
    assert set(get_args(LinkTypeName)) == {t.value for t in LinkType}


@pytest.mark.parametrize(
    ("tool", "arguments", "field"),
    [
        ("search_items", {"q": "a", "sort": "newest"}, "sort"),
        ("create_item", {"title": "a", "priority": "p1"}, "priority"),
        ("summarize_items", {"group_by": ["colour"]}, "group_by"),
        ("receive_messages", {"wait_secs": 120}, "wait_secs"),
    ],
)
async def test_a_value_outside_the_set_names_the_argument(
    tool: str, arguments: dict[str, Any], field: str
) -> None:
    server = await make_server(await make_service())
    response = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    result = response["result"]
    payload = json.loads(result["content"][0]["text"])
    assert result["isError"] is True and payload["code"] == "validation"
    assert payload["details"]["field"].split("[")[0] == field
