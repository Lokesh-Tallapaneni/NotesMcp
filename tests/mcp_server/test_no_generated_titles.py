"""Tool schemas carry no generated ``title`` keys: they repeat the property or model name.

A property that is itself called ``title`` (an item's title) is data and stays.
"""

from __future__ import annotations

from typing import Any

from tests.mcp_server.test_listing_budget import _listed_tools


def _generated_titles(node: Any, path: str, out: list[str]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "title" and isinstance(value, str):
                out.append(path)
            elif key in ("properties", "$defs") and isinstance(value, dict):
                for name, sub in value.items():
                    _generated_titles(sub, f"{path}/{key}/{name}", out)
            elif key not in ("default", "examples", "const", "enum"):
                _generated_titles(value, f"{path}/{key}", out)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            _generated_titles(value, f"{path}[{i}]", out)


async def test_no_tool_schema_carries_a_generated_title() -> None:
    found: list[str] = []
    for tool in await _listed_tools():
        for part in ("inputSchema", "outputSchema"):
            _generated_titles(tool.get(part), f"{tool['name']}/{part}", found)
    assert found == [], f"{len(found)} generated titles, e.g. {found[:5]}"


async def test_an_item_title_property_is_still_listed() -> None:
    tools = {t["name"]: t for t in await _listed_tools()}
    assert "title" in tools["create_item"]["inputSchema"]["properties"]
