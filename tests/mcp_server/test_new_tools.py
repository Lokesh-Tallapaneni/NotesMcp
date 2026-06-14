from __future__ import annotations

import pytest

from tests.mcp_server._helpers import (
    add_item_via_service,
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
async def test_recent_activity_returns_event_list() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await add_item_via_service(svc, title="alpha")
    out = await mcp_call(server, "recent_activity", limit=5)
    assert isinstance(out["events"], list)
    assert out["events"][0]["title"] == "alpha"
    assert out["events"][0]["kind"] in {"created", "completed", "archived", "edited"}


@pytest.mark.asyncio
async def test_ready_to_work_excludes_blocked() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A", is_task=True)
    b = await add_item_via_service(svc, title="B", is_task=True)
    await mcp_call(server, "add_dependency", blocker_id=a["id"], blocked_id=b["id"])
    out = await mcp_call(server, "ready_to_work")
    titles = {i["title"] for i in out["items"]}
    assert "A" in titles
    assert "B" not in titles


@pytest.mark.asyncio
async def test_stale_tasks_returns_items() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "stale_tasks", min_age_days=14)
    assert "items" in out
    assert isinstance(out["items"], list)


@pytest.mark.asyncio
async def test_backend_info_for_local_source() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "backend_info")
    assert out == {"backend": "local", "identity": {}, "is_remote": False}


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
    out = await mcp_call(server, "list_sources")
    names = {s["name"] for s in out["sources"]}
    assert "local" in names


@pytest.mark.asyncio
async def test_source_status_returns_status_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "source_status", name="local")
    assert "items_cached" in out


@pytest.mark.asyncio
async def test_sync_source_local_returns_ok() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync_source", name="local")
    assert out.get("outcome") == "ok"


@pytest.mark.asyncio
async def test_sync_all_returns_results_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync_all")
    assert "results" in out


@pytest.mark.asyncio
async def test_source_health_check_local_is_healthy() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "source_health_check", name="local")
    assert out["healthy"] is True


@pytest.mark.asyncio
async def test_find_assigned_to_me_returns_items_list() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "find_assigned_to_me")
    assert "items" in out
