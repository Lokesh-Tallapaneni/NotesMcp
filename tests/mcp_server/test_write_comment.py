"""write_comment posts a comment, or with comment_id edits one, in one tool."""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    list_tool_names,
    make_server,
    make_service,
    mcp_call,
)

pytestmark = pytest.mark.asyncio


async def test_comment_id_edits_the_comment_it_names() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    posted = await mcp_call(server, "write_comment", item_id=item["id"], body="first")
    edited = await mcp_call(
        server, "write_comment", item_id=item["id"], comment_id=posted["id"], body="second"
    )
    assert edited["id"] == posted["id"]
    assert edited["body"] == "second" and edited["edited"] is True
    thread = await mcp_call(server, "list_comments", item_id=item["id"])
    assert [c["body"] for c in thread["items"]] == ["second"]


@pytest.mark.parametrize(
    "extra",
    [
        {"record_id": "r1"},
        {"idempotency_key": "k1"},
        {"expected_updated_at": "2026-01-01T00:00:00Z"},
    ],
)
async def test_an_edit_refuses_what_only_a_new_comment_takes(extra: dict[str, str]) -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="kept here")
    posted = await mcp_call(server, "write_comment", item_id=item["id"], body="first")
    with pytest.raises(McpToolError) as err:
        await mcp_call(
            server, "write_comment", comment_id=posted["id"], body="x", item_id=item["id"], **extra
        )
    assert err.value.code == "validation"


async def test_the_create_and_update_comment_tools_are_gone() -> None:
    names = await list_tool_names(await make_server(await make_service()))
    assert "write_comment" in names
    assert not names & {"create_comment", "update_comment"}
