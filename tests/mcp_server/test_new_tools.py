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


@pytest.mark.asyncio
async def test_list_tags_returns_known_tags() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await add_item_via_service(svc, title="t", tags=["alpha", "beta"])
    out = await mcp_call(server, "list_tags")
    names = {t["name"] for t in out["items"]}
    assert {"alpha", "beta"}.issubset(names)


@pytest.mark.asyncio
async def test_the_change_log_is_an_mcp_tool() -> None:
    # Agents read the same change log as the Activity page: diffs, review state, refused writes.
    svc = await make_service()
    server = await make_server(svc)
    assert "list_activity" in await list_tool_names(server)


@pytest.mark.asyncio
async def test_ready_to_work_excludes_blocked() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A", is_task=True)
    b = await add_item_via_service(svc, title="B", is_task=True)
    await mcp_call(
        server, "create_link", from_item_id=a["id"], to_item_id=b["id"], link_type="blocks"
    )
    # find_items(ready_only=True) is the ready-to-work read.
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
    out = await mcp_call(server, "list_sources")
    assert isinstance(out["items"], list)


@pytest.mark.asyncio
async def test_list_tags_says_when_it_is_the_last_page() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_tags")
    assert out["next_cursor"] is None and out["limit"] > 0


@pytest.mark.asyncio
async def test_list_sources_returns_local() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_sources")
    names = {s["name"] for s in out["items"]}
    assert "local" in names


@pytest.mark.asyncio
async def test_list_sources_narrows_to_one_source_with_its_rate_limit() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_sources", source="local")
    (row,) = out["items"]
    assert row["name"] == "local" and "items_total" in row
    # Every row says when a provider's rate limit frees up (null when none is known).
    assert {"ratelimit_remaining", "ratelimit_resets_at", "next_retry_after"} <= row.keys()
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "list_sources", source="nosuchsource")
    assert err.value.code == "unknown_source"


@pytest.mark.asyncio
async def test_a_live_ping_names_one_source() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "list_sources", live=True)
    assert err.value.code == "validation"
    assert "get_source" not in await list_tool_names(server)


async def test_get_source_counts_items_as_list_sources_does() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await add_item_via_service(svc, title="kept")
    gone = await add_item_via_service(svc, title="archived")
    await svc.archive_item(gone["id"])
    listed = await mcp_call(server, "list_sources")
    card = next(s for s in listed["items"] if s["name"] == "local")
    (one,) = (await mcp_call(server, "list_sources", source="local"))["items"]
    assert one["items_total"] == card["items_total"] == 1


@pytest.mark.asyncio
async def test_sync_source_local_returns_ok() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync_sources", source="local")
    # sync() now returns a uniform {results: {name -> SyncResult}} shape for
    # both single-source and all-source calls (was a bare SyncResult).
    assert out["results"]["local"]["outcome"] == "ok"


@pytest.mark.asyncio
async def test_sync_all_returns_results_dict() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "sync_sources")
    assert "results" in out


@pytest.mark.asyncio
async def test_source_health_check_local_is_healthy() -> None:
    svc = await make_service()
    server = await make_server(svc)
    out = await mcp_call(server, "list_sources", source="local", live=True)
    assert out["items"][0]["live"]["healthy"] is True


@pytest.mark.asyncio
async def test_find_assigned_to_me_returns_items_list() -> None:
    svc = await make_service()
    server = await make_server(svc)
    # find_assigned_to_me is HTTP-only now; assert the demotion.
    assert "find_assigned_to_me" not in await list_tool_names(server)
