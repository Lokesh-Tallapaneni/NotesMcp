"""A read key is refused before any input check, and the refusal is logged over MCP too."""

from __future__ import annotations

import pytest

from notesmcp.security.scope import Actor, acting_as
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call

READER = Actor(prefix="nmk_read", label="reader", scope="read")
WRITER = Actor(prefix="nmk_write", label="writer", scope="write")


async def test_delete_link_checks_scope_before_the_link_type() -> None:
    server = await make_server(await make_service())
    with acting_as(READER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "delete_link", from_item_id="a", to_item_id="b", link_type="??")
    assert ctx.value.code == "insufficient_scope"


async def test_delete_link_still_validates_for_a_write_key() -> None:
    server = await make_server(await make_service())
    with acting_as(WRITER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "delete_link", from_item_id="a", to_item_id="b", link_type="??")
    assert ctx.value.code == "validation"


async def test_agent_broadcast_needs_write_even_with_no_peers() -> None:
    server = await make_server(await make_service())
    with acting_as(READER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "broadcast_message", body="hello")
    assert ctx.value.code == "insufficient_scope"


async def test_agent_broadcast_with_no_peers_is_fine_for_a_write_key() -> None:
    server = await make_server(await make_service())
    with acting_as(WRITER):
        out = await mcp_call(server, "broadcast_message", body="hello")
    assert out["sent_to"] == []


async def test_a_refused_update_item_over_mcp_is_logged() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await mcp_call(server, "create_item", title="t")
    with acting_as(READER), pytest.raises(McpToolError):
        await mcp_call(server, "update_item", item_id=item["id"], title="nope")
    history = await mcp_call(server, "list_item_history", item_id=item["id"])
    assert any(
        c["op"] == "refused:update_item:write" and c["actor"] == "reader" for c in history["items"]
    )


async def test_import_remote_checks_scope_before_the_source() -> None:
    server = await make_server(await make_service())
    with acting_as(READER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "import_item", source="github", external_id="a/b#1")
    assert ctx.value.code == "insufficient_scope"


async def test_import_remote_for_a_write_key_reports_the_unconfigured_source() -> None:
    server = await make_server(await make_service())
    with acting_as(WRITER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "import_item", source="github", external_id="a/b#1")
    assert ctx.value.code == "source_not_configured"


@pytest.mark.parametrize("arguments", [{"title": 5}, {"title": "x", "zzz": 1}, {"zzz": 1}])
async def test_create_item_checks_scope_before_its_arguments(arguments: dict[str, object]) -> None:
    server = await make_server(await make_service())
    with acting_as(READER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", **arguments)
    assert ctx.value.code == "insufficient_scope"


async def test_create_item_still_names_an_unknown_argument_for_a_write_key() -> None:
    server = await make_server(await make_service())
    with acting_as(WRITER), pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "create_item", title="x", zzz=1)
    assert ctx.value.code == "validation"
