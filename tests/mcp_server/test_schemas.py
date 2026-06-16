"""Drift guard for the 52-tool MCP surface.

Ten tools are dual-exposed via web API routes carrying
`expose_as_mcp_tool=True`. The remaining 42 are `Tools`-class methods
registered through `app.mcp_tool`. The advertised list — measured by
actually dispatching `tools/list` against a built server — must total
52 and contain every key in `TOOL_DESCRIPTIONS` plus the ten dual-
exposed route names.
"""

from __future__ import annotations

import asyncio
import inspect

import pytest
from veloce.contrib.mcp.server import MCPServer

from notesmcp.core.services import ItemService
from notesmcp.mcp_server.schemas import TOOL_DESCRIPTIONS
from notesmcp.mcp_server.server import build_mcp_app
from notesmcp.mcp_server.tools import Tools, build_tools
from tests.core.fake_adapter import FakeAdapter

# These ten names come from web routes (expose_as_mcp_tool=True), not
# from Tools-class methods. Kept in lock-step with web/app.py.
DUAL_EXPOSED_TOOL_NAMES = frozenset(
    {
        "add_item",
        "archive_item",
        "get_item",
        "link_items",
        "list_links",
        "mark_done",
        "mark_undone",
        "set_body",
        "snooze",
        "unlink_items",
    }
)


def _public_tool_methods() -> set[str]:
    return {
        name
        for name, _ in inspect.getmembers(Tools, predicate=inspect.isfunction)
        if not name.startswith("_")
    }


@pytest.fixture
def advertised_tools() -> set[str]:
    """Spin up a server with a fake adapter and read the actual tools/list."""

    async def _go() -> set[str]:
        adapter = FakeAdapter()
        await adapter.open()
        await adapter.migrate()
        svc = ItemService(adapter=adapter)
        app = build_mcp_app(svc, build_tools(svc))
        server = MCPServer(app)
        await server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "drift-guard", "version": "0"},
                },
            }
        )
        await server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
        resp = await server.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        return {t["name"] for t in resp["result"]["tools"]}

    return asyncio.run(_go())


def test_every_tools_method_has_a_description() -> None:
    expected = _public_tool_methods()
    described = set(TOOL_DESCRIPTIONS)
    missing = expected - described
    extra = described - expected
    assert not missing, f"tools.Tools has methods with no description: {missing}"
    assert not extra, f"TOOL_DESCRIPTIONS has entries with no method: {extra}"


def test_dual_exposed_names_not_in_tools_class() -> None:
    """The 10 dual-exposed names must not also exist on Tools (avoid dupes)."""
    overlap = DUAL_EXPOSED_TOOL_NAMES & _public_tool_methods()
    assert not overlap, f"these names live in both Tools and web routes: {overlap}"


def test_descriptions_are_non_empty() -> None:
    for name, description in TOOL_DESCRIPTIONS.items():
        assert description, f"{name} has empty description"
        assert len(description) >= 20, (
            f"{name} description is suspiciously short ({len(description)} chars)"
        )


def test_advertises_exactly_fifty_two_tools(advertised_tools: set[str]) -> None:
    assert len(advertised_tools) == 52, sorted(advertised_tools)


def test_advertised_tools_match_registry_union(advertised_tools: set[str]) -> None:
    expected = set(TOOL_DESCRIPTIONS) | DUAL_EXPOSED_TOOL_NAMES
    missing = expected - advertised_tools
    extra = advertised_tools - expected
    assert not missing, f"expected tools not advertised: {missing}"
    assert not extra, f"unexpected tools advertised: {extra}"
