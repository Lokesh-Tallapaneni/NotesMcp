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
async def test_backend_info_for_fake_adapter() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "backend_info")
    assert out == {"backend": "fake", "identity": {}, "is_remote": False}


@pytest.mark.asyncio
async def test_list_tags_includes_truncated_flag() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_tags")
    assert out["truncated"] is False
