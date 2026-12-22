"""Wire-level coverage for organize-style tools (projects, tags, deps).

Stage 3a moved these tools off the ``Tools`` class. Tests dispatch
through ``mcp_call`` so the schema, error-handler, and wire-format
contracts are all exercised on the production path.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from notesmcp.aggregator.service import AggregatorService
from tests.mcp_server._helpers import (
    McpToolError,
    add_item_via_service,
    list_tool_names,
    make_server,
    make_service,
    mcp_call,
)


@pytest_asyncio.fixture
async def server_and_service():  # type: ignore[no-untyped-def]
    svc = await make_service()
    server = await make_server(svc)
    return server, svc


async def test_create_project_and_set_project(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    p = await mcp_call(server, "create_project", name="Work")
    item = await add_item_via_service(svc, title="t")
    # set_project is not yet migrated (Stage 3b); call through service.
    assert isinstance(svc, AggregatorService)
    updated = await svc.set_project(item["id"], p["id"])
    assert updated.project_id == p["id"]


async def test_add_and_remove_tags(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    item = await add_item_via_service(svc, title="t")
    with_tags = await mcp_call(server, "update_item", item_id=item["id"], add_tags=["foo", "bar"])
    assert len(with_tags["tag_ids"]) == 2
    less = await mcp_call(server, "update_item", item_id=item["id"], remove_tags=["foo"])
    assert len(less["tag_ids"]) == 1


async def test_rename_and_move_project(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _svc = server_and_service
    p = await mcp_call(server, "create_project", name="P")
    c = await mcp_call(server, "create_project", name="C", parent_id=p["id"])
    renamed = await mcp_call(server, "update_project", project_id=c["id"], name="C2")
    assert renamed["name"] == "C2" and renamed["parent_id"] == p["id"]
    moved = await mcp_call(server, "update_project", project_id=c["id"], parent_id=None)
    assert moved["parent_id"] is None and moved["name"] == "C2"


async def test_update_project_archives_and_restores(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _svc = server_and_service
    p = await mcp_call(server, "create_project", name="P")
    archived = await mcp_call(server, "update_project", project_id=p["id"], archived=True)
    assert archived["id"] == p["id"] and archived["archived"] is True
    restored = await mcp_call(server, "update_project", project_id=p["id"], archived=False)
    assert restored["archived"] is False and restored["moved_to_root"] is False


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"archived": None}, "true archives"),
        ({"archived": True, "name": "Q"}, "on its own"),
    ],
    ids=["null", "with-a-rename"],
)
async def test_update_project_archived_is_checked(  # type: ignore[no-untyped-def]
    server_and_service, fields: dict[str, object], reason: str
) -> None:
    server, _svc = server_and_service
    p = await mcp_call(server, "create_project", name="P")
    with pytest.raises(McpToolError) as raised:
        await mcp_call(server, "update_project", project_id=p["id"], **fields)
    assert raised.value.code == "validation" and reason in raised.value.message
    (kept,) = (await mcp_call(server, "list_projects", ids=[p["id"]]))["items"]
    assert kept["archived"] is False


async def test_list_projects(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _svc = server_and_service
    await mcp_call(server, "create_project", name="A")
    await mcp_call(server, "create_project", name="B")
    out = await mcp_call(server, "list_projects")
    assert {p["name"] for p in out["items"]} == {"A", "B"}


async def test_remove_dependency(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    a = await add_item_via_service(svc, title="a", is_task=True)
    b = await add_item_via_service(svc, title="b", is_task=True)
    edge = {"from_item_id": a["id"], "to_item_id": b["id"], "link_type": "blocks"}
    await mcp_call(server, "create_link", **edge)
    await mcp_call(server, "delete_link", **edge)
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "delete_link", **edge)
    assert err.value.code == "not_found"


async def test_a_blocks_link_is_a_dependency_with_its_rules(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, svc = server_and_service
    a = await add_item_via_service(svc, title="a", is_task=True)
    b = await add_item_via_service(svc, title="b", is_task=True)
    made = await mcp_call(
        server, "create_link", from_item_id=a["id"], to_item_id=b["id"], link_type="blocks"
    )
    assert made["link_type"] == "blocks"
    found = await mcp_call(server, "get_item", item_id=b["id"])
    assert [w["id"] for w in found["relationships"]["waits_on"]] == [a["id"]]
    # A loop and an item blocking itself are refused, as before.
    with pytest.raises(McpToolError) as err:
        await mcp_call(
            server, "create_link", from_item_id=b["id"], to_item_id=a["id"], link_type="blocks"
        )
    assert err.value.code == "cycle_detected"
    with pytest.raises(McpToolError):
        await mcp_call(
            server, "create_link", from_item_id=a["id"], to_item_id=a["id"], link_type="blocks"
        )
    # Dependencies are between items only.
    with pytest.raises(McpToolError) as err:
        await mcp_call(
            server, "create_link", from_record_id="r1", to_item_id=a["id"], link_type="blocks"
        )
    assert err.value.code == "validation"
    # expected_updated_at belongs to a dependency, not to a plain link.
    with pytest.raises(McpToolError) as err:
        await mcp_call(
            server,
            "create_link",
            from_item_id=a["id"],
            to_item_id=b["id"],
            expected_updated_at="2026-01-01T00:00:00+00:00",
        )
    assert err.value.code == "validation"


async def test_dependencies_have_no_tools_of_their_own(server_and_service) -> None:  # type: ignore[no-untyped-def]
    server, _ = server_and_service
    assert not await list_tool_names(server) & {"create_dependency", "delete_dependency"}
