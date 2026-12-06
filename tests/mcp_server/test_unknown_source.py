"""A source filter naming no source is unknown_source, not an empty answer."""

from __future__ import annotations

from typing import Any

import pytest

from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call

CALLS: list[tuple[str, dict[str, Any]]] = [
    ("find_items", {"source": "nope"}),
    ("find_items", {"text": "x", "source": "nope"}),
    ("summarize_items", {"group_by": ["source"], "source": "nope"}),
    ("get_stats", {"source": "nope"}),
    ("find_items", {"source": "nope", "external_id": "1"}),
    ("import_item", {"source": "nope", "external_id": "1"}),
    ("bulk_update_items", {"action": "archive", "query": {"source": "nope"}}),
]


@pytest.mark.parametrize(("tool", "arguments"), CALLS, ids=[c[0] for c in CALLS])
async def test_an_unknown_source_is_unknown_source(tool: str, arguments: dict[str, Any]) -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, tool, **arguments)
    assert ctx.value.code == "unknown_source" and "local" in ctx.value.message


async def test_a_known_but_disabled_source_still_filters_the_cache() -> None:
    server = await make_server(await make_service())
    out = await mcp_call(server, "find_items", source="github")
    assert out["items"] == []


async def test_a_provider_lookup_on_a_disabled_source_is_not_configured() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "find_items", source="github", external_id="1")
    assert ctx.value.code == "source_not_configured"


async def test_an_enabled_source_filter_still_works() -> None:
    server = await make_server(await make_service())
    await mcp_call(server, "create_item", title="x")
    out = await mcp_call(server, "find_items", source="local")
    assert [i["title"] for i in out["items"]] == ["x"]


async def test_import_remote_on_local_explains_what_it_takes() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "import_item", source="local", external_id="1")
    assert ctx.value.code == "validation" and "remote_hits" in ctx.value.message
