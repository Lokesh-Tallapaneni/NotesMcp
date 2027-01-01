"""A [[Title]] that cannot be linked comes back as a warning instead of vanishing."""

from __future__ import annotations

from tests.mcp_server._helpers import make_server, make_service, mcp_call


async def test_a_missing_title_is_a_warning() -> None:
    server = await make_server(await make_service())
    out = await mcp_call(server, "create_item", title="n", body="see [[Nowhere]]")
    assert out["warnings"] == ["[[Nowhere]] is not linked yet: no item has that title"]


async def test_an_ambiguous_title_is_a_warning() -> None:
    server = await make_server(await make_service())
    await mcp_call(server, "create_item", title="Plan")
    await mcp_call(server, "create_item", title="plan")
    note = await mcp_call(server, "create_item", title="n")
    out = await mcp_call(server, "update_item", item_id=note["id"], body="see [[Plan]]")
    assert len(out["warnings"]) == 1 and "2 items have that title" in out["warnings"][0]
    # The way out names a tool the agent has (create_link), not an internal method.
    assert "link by id with create_link" in out["warnings"][0]
    tools = await server.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    )
    assert "create_link" in {t["name"] for t in tools["result"]["tools"]}


async def test_a_unique_title_links_without_a_warning() -> None:
    server = await make_server(await make_service())
    await mcp_call(server, "create_item", title="Plan")
    out = await mcp_call(server, "create_item", title="n", body="see [[Plan]]")
    assert out["warnings"] == []
    links = await mcp_call(server, "list_links", item_id=out["id"])
    assert [(link["direction"], link["item_title"]) for link in links["items"]] == [
        ("outgoing", "Plan")
    ]


async def test_an_item_that_takes_an_old_title_is_told_which_links_stay() -> None:
    server = await make_server(await make_service())
    first = await mcp_call(server, "create_item", title="Old")
    note = await mcp_call(server, "create_item", title="n", body="[[Old]]")
    await mcp_call(server, "update_item", item_id=first["id"], title="New")
    made = await mcp_call(server, "create_item", title="Old")
    assert made["warnings"] == ["links already written as [[Old]] stay on 'New'"]
    edited = await mcp_call(server, "update_item", item_id=note["id"], body="see [[Old]]")
    assert len(edited["warnings"]) == 1 and "[[Old]] stays on 'New'" in edited["warnings"][0]
    links = await mcp_call(server, "list_links", item_id=note["id"])
    assert [link["item_id"] for link in links["items"]] == [first["id"]]
