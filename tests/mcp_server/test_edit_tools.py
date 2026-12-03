"""Wire-level coverage for dual-exposed edit tools (set_body, archive_item)."""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


async def test_update_item() -> None:
    svc = await make_service()
    server = await make_server(svc)
    created = await add_item_via_service(svc, title="orig")
    updated = await mcp_call(server, "update_item", item_id=created["id"], title="new")
    assert updated["title"] == "new"


async def test_set_body_via_update_item() -> None:
    # set_body is now HTTP-only; the MCP surface uses the consolidated
    # update_item tool for field edits (N-004 curation).
    svc = await make_service()
    server = await make_server(svc)
    created = await add_item_via_service(svc, title="t")
    updated = await mcp_call(server, "update_item", item_id=created["id"], body="new body")
    assert updated["body"] == "new body"


async def test_archive_item() -> None:
    svc = await make_service()
    server = await make_server(svc)
    created = await add_item_via_service(svc, title="t")
    result = await mcp_call(server, "update_item", item_id=created["id"], archived=True)
    assert result["archived"] is True


async def test_archive_missing_maps_not_found() -> None:
    svc = await make_service()
    server = await make_server(svc)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "update_item", item_id="01" + "Z" * 24, archived=True)
    assert ctx.value.code == "not_found"
