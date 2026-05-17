"""Catalog drift guard. If a new tool is added to Tools, this test forces a schema."""

from __future__ import annotations

import inspect

from notesmcp.mcp_server.schemas import tool_catalog, tool_names
from notesmcp.mcp_server.tools import Tools


def _public_tool_methods() -> set[str]:
    return {
        name
        for name, _ in inspect.getmembers(Tools, predicate=inspect.isfunction)
        if not name.startswith("_")
    }


def test_catalog_covers_every_public_tools_method() -> None:
    expected = _public_tool_methods()
    catalog = tool_names()
    missing = expected - catalog
    extra = catalog - expected
    assert not missing, f"tools.Tools has methods with no schema: {missing}"
    assert not extra, f"schemas.tool_catalog has entries with no method: {extra}"


def test_every_tool_has_description_and_object_schema() -> None:
    for tool in tool_catalog():
        assert tool.description, f"{tool.name} missing description"
        assert tool.inputSchema.get("type") == "object", f"{tool.name} inputSchema not an object"
        assert tool.inputSchema.get("additionalProperties") is False, (
            f"{tool.name} should reject additionalProperties to surface caller typos"
        )


def test_required_fields_are_declared_in_properties() -> None:
    for tool in tool_catalog():
        props = set(tool.inputSchema.get("properties", {}).keys())
        required = set(tool.inputSchema.get("required", []))
        missing = required - props
        assert not missing, f"{tool.name} requires {missing} but they aren't in properties"
