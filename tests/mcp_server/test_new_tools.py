from __future__ import annotations

import pytest

from tests.mcp_server._helpers import (
    add_item_via_service,
    list_tool_names,
    make_server,
    make_service,
    mcp_call,
)


@pytest.mark.asyncio
async def test_list_tags_returns_known_tags() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await add_item_via_service(svc, title="t", tags=["alpha", "beta"])
    out = await mcp_call(server, "list_tags")
    names = {t["name"] for t in out["tags"]}
    assert {"alpha", "beta"}.issubset(names)


@pytest.mark.asyncio
async def test_recent_activity_demoted_from_mcp() -> None:
    # recent_activity is HTTP-only after the N-004 curation; agents use
    # find_items / today instead. Assert it is no longer an MCP tool.
    svc = await make_service()
    server = await make_server(svc)
    assert "recent_activity" not in await list_tool_names(server)


@pytest.mark.asyncio
async def test_ready_to_work_excludes_blocked() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A", is_task=True)
    b = await add_item_via_service(svc, title="B", is_task=True)
    await mcp_call(
        server, "manage_dependency", action="add", blocker_id=a["id"], blocked_id=b["id"]
    )
    # ready_to_work is HTTP-only now; the same result comes from find_items.
    out = await mcp_call(server, "find_items", ready_only=True)
    titles = {i["title"] for i in out["items"]}
    assert "A" in titles
    assert "B" not in titles


@pytest.mark.asyncio
async def test_stale_tasks_returns_items() -> None:
    svc = await make_service()
    server = await make_server(svc)
    # stale_tasks is HTTP-only now; assert the demotion.
    assert "stale_tasks" not in await list_tool_names(server)


@pytest.mark.asyncio
async def test_backend_info_for_local_source() -> None:
    svc = await make_service()
    server = await make_server(svc)
    # backend_info folded into sources(); it is no longer its own MCP tool.
    assert "backend_info" not in await list_tool_names(server)
    out = await mcp_call(server, "sources")
    assert isinstance(out["sources"], list)


@pytest.mark.asyncio
async def test_list_tags_includes_truncated_flag() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_tags")
    assert out["truncated"] is False


@pytest.mark.asyncio
async def test_list_sources_returns_local() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sources")
    names = {s["name"] for s in out["sources"]}
    assert "local" in names


@pytest.mark.asyncio
async def test_source_status_returns_status_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sources", detail="status", name="local")
    assert "items_cached" in out


@pytest.mark.asyncio
async def test_sync_source_local_returns_ok() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync", source="local")
    # sync() now returns a uniform {results: {name -> SyncResult}} shape for
    # both single-source and all-source calls (was a bare SyncResult).
    assert out["results"]["local"]["outcome"] == "ok"


@pytest.mark.asyncio
async def test_sync_all_returns_results_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync")
    assert "results" in out


@pytest.mark.asyncio
async def test_source_health_check_local_is_healthy() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sources", detail="health", name="local")
    assert out["healthy"] is True


@pytest.mark.asyncio
async def test_find_assigned_to_me_returns_items_list() -> None:
    svc = await make_service()
    server = await make_server(svc)
    # find_assigned_to_me is HTTP-only now; assert the demotion.
    assert "find_assigned_to_me" not in await list_tool_names(server)
