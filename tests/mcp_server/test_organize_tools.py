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
    assert (await mcp_call(server, "get_project", project_id=p["id"]))["archived"] is False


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
    await mcp_call(server, "create_dependency", blocker_id=a["id"], blocked_id=b["id"])
    await mcp_call(server, "delete_dependency", blocker_id=a["id"], blocked_id=b["id"])
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "delete_dependency", blocker_id=a["id"], blocked_id=b["id"])
    assert err.value.code == "not_found"
