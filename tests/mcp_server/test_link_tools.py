from __future__ import annotations

import pytest

from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    make_server,
    make_service,
    mcp_call,
)


@pytest.mark.asyncio
async def test_manage_link_tool_validates_link_type() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A")
    b = await add_item_via_service(svc, title="B")
    with pytest.raises(McpToolError) as excinfo:
        await mcp_call(
            server,
            "manage_link",
            action="add",
            from_item_id=a["id"],
            to_item_id=b["id"],
            link_type="bogus_kind",
        )
    assert excinfo.value.code == "validation"


@pytest.mark.asyncio
async def test_manage_link_tool_returns_ok_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A")
    b = await add_item_via_service(svc, title="B")
    res = await mcp_call(
        server,
        "manage_link",
        action="add",
        from_item_id=a["id"],
        to_item_id=b["id"],
        link_type="related_to",
    )
    assert res["ok"] is True
    assert res["from_item_id"] == a["id"]
    assert res["to_item_id"] == b["id"]
    assert res["link_type"] == "related_to"


@pytest.mark.asyncio
async def test_list_links_tool_response_shape() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A")
    b = await add_item_via_service(svc, title="B")
    await mcp_call(
        server,
        "manage_link",
        action="add",
        from_item_id=a["id"],
        to_item_id=b["id"],
        link_type="references",
    )
    res = await mcp_call(server, "list_links", item_id=a["id"])
    (link,) = res["items"]
    assert (link["direction"], link["item_id"], link["link_type"]) == (
        "outgoing",
        b["id"],
        "references",
    )
    assert res["next_cursor"] is None
