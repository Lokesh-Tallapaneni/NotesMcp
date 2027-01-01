"""MCP tools added from claudedocs/mcp-tool-gaps.md, each with a positive and a negative case."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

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


async def test_new_tools_are_published() -> None:
    server = await make_server(await make_service())
    names = await list_tool_names(server)
    assert "list_activity" in names
    # One project is read with list_projects(ids=...); get_item answers the relationships.
    assert not names & {"get_project", "get_item_relationships"}


# --- get_item ids --------------------------------------------------------------------------------


async def test_get_item_by_ids_returns_items_in_the_order_given_and_skips_unknown_ids() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="A")
    b = await add_item_via_service(svc, title="B")
    out = await mcp_call(server, "get_item", ids=[b["id"], "01NOSUCHITEM000000000000", a["id"]])
    assert [i["title"] for i in out["items"]] == ["B", "A"]


async def test_get_item_by_ids_rejects_more_than_100_ids() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError):
        await mcp_call(server, "get_item", ids=[f"id{i}" for i in range(101)])


# --- item_history ---------------------------------------------------------------------------


async def test_item_history_lists_changes_and_404s_for_unknown_items() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="History")
    await mcp_call(server, "update_item", item_id=item["id"], title="History 2")
    out = await mcp_call(server, "list_activity", item_id=item["id"])
    assert {c["item_id"] for c in out["items"]} == {item["id"]}
    assert any(c["op"] == "update_item" for c in out["items"])
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "list_activity", item_id="01NOSUCHITEM000000000000")
    assert err.value.code == "not_found"


# --- find_items filters ---------------------------------------------------------------------


async def test_find_items_filters_inbox_due_and_age() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = await svc.create_project(name="P")
    await add_item_via_service(svc, title="inbox one")
    await add_item_via_service(svc, title="filed", project_id=str(project.id))
    inbox = await mcp_call(server, "find_items", no_project=True)
    assert [i["title"] for i in inbox["items"]] == ["inbox one"]

    undated = await mcp_call(server, "find_items", has_due=False)
    assert {i["title"] for i in undated["items"]} == {"inbox one", "filed"}
    dated = await mcp_call(server, "find_items", has_due=True)
    assert dated["items"] == []

    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    past = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    assert (await mcp_call(server, "find_items", created_after=future))["items"] == []
    assert len((await mcp_call(server, "find_items", created_after=past))["items"]) == 2
    assert (await mcp_call(server, "find_items", updated_before=past))["items"] == []
    assert len((await mcp_call(server, "find_items", updated_before=future))["items"]) == 2


async def test_find_items_rejects_a_malformed_date_filter() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError):
        await mcp_call(server, "find_items", updated_before="not a date")


# --- list_projects ids ---------------------------------------------------------------------


async def test_list_projects_reads_projects_by_id_in_order_archived_too() -> None:
    svc = await make_service()
    server = await make_server(svc)
    alpha = str((await svc.create_project(name="Alpha")).id)
    beta = str((await svc.create_project(name="Beta")).id)
    await mcp_call(server, "update_project", project_id=beta, archived=True)
    unknown = "01NOSUCHPROJECT0000000000"
    out = await mcp_call(server, "list_projects", ids=[beta, unknown, alpha])
    assert [p["name"] for p in out["items"]] == ["Beta", "Alpha"]
    assert out["items"][0]["archived"] is True and out["next_cursor"] is None


async def test_list_projects_by_id_takes_no_other_argument() -> None:
    svc = await make_service()
    server = await make_server(svc)
    alpha = str((await svc.create_project(name="Alpha")).id)
    for extra in ({"include_archived": True}, {"cursor": "x"}):
        with pytest.raises(McpToolError) as err:
            await mcp_call(server, "list_projects", ids=[alpha], **extra)
        assert err.value.code == "validation"
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "list_projects", ids=[alpha] * 101)
    assert err.value.code == "validation"


# --- restore_item ---------------------------------------------------------------------------


async def test_restore_item_undoes_archive() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="Gone")
    await mcp_call(server, "update_item", item_id=item["id"], archived=True)
    assert (await mcp_call(server, "find_items"))["items"] == []
    await mcp_call(server, "update_item", item_id=item["id"], archived=False)
    assert [i["title"] for i in (await mcp_call(server, "find_items"))["items"]] == ["Gone"]


async def test_restore_item_404s_for_unknown_item() -> None:
    server = await make_server(await make_service())
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "update_item", item_id="01NOSUCHITEM000000000000", archived=False)
    assert err.value.code == "not_found"


# --- get_item external_id -------------------------------------------------------------------------


async def test_get_item_by_external_id_reads_a_synced_item_in_full() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await svc.cache.upsert_item(
        id="01GHITEM00000000000000000",
        source="local",
        external_id="local-1",
        title="Mirrored",
    )
    hit = await mcp_call(server, "get_item", source="local", external_id="local-1")
    assert hit["item"]["title"] == "Mirrored" and "relationships" in hit and "items" not in hit
    with pytest.raises(McpToolError, match="not synced yet") as missing:
        await mcp_call(server, "get_item", source="local", external_id="nope")
    assert missing.value.code == "not_found"


# --- tag tools -------------------------------------------------------------------------------


async def _tag_id(server: Any, name: str) -> str:
    tags = (await mcp_call(server, "list_tags"))["items"]
    return str(next(t["id"] for t in tags if t["name"] == name))


async def test_rename_merge_and_delete_tags_by_id() -> None:
    svc = await make_service()
    server = await make_server(svc)
    a = await add_item_via_service(svc, title="a", tags=["old", "keep"])
    b = await add_item_via_service(svc, title="b", tags=["dup"])

    renamed = await mcp_call(server, "update_tag", tag_id=await _tag_id(server, "old"), name="new")
    assert renamed["name"] == "new"

    keep = await _tag_id(server, "keep")
    # A name another tag has merges into that tag.
    kept = await mcp_call(server, "update_tag", tag_id=await _tag_id(server, "dup"), name="keep")
    assert kept["name"] == "keep" and kept["id"] == keep
    found = await mcp_call(server, "get_item", item_id=b["id"])
    assert found["tag_names"] == ["keep"]

    await mcp_call(server, "delete_tag", tag_id=keep)
    after = await mcp_call(server, "get_item", item_id=a["id"])
    assert after["tag_names"] == ["new"]


async def test_tag_tools_refuse_bad_requests() -> None:
    svc = await make_service()
    server = await make_server(svc)
    await add_item_via_service(svc, title="a", tags=["one", "two"])
    one = await _tag_id(server, "one")
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "update_tag", tag_id="01NOSUCHTAG0000000000000000", name="x")
    assert err.value.code == "not_found"
    with pytest.raises(McpToolError):
        await mcp_call(server, "update_tag", tag_id=one)
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "update_tag", tag_id=one, name="   ")
    assert err.value.code == "validation"


async def test_tags_are_changed_through_one_update_tool() -> None:
    server = await make_server(await make_service())
    names = await list_tool_names(server)
    assert "update_tag" in names
    assert not names & {"rename_tag", "merge_tags"}


# --- bulk_apply: complete / move / set_due --------------------------------------------------


async def test_bulk_apply_complete_move_and_set_due() -> None:
    svc = await make_service()
    server = await make_server(svc)
    project = await svc.create_project(name="Target")
    for n in range(3):
        await add_item_via_service(svc, title=f"task {n}", is_task=True)

    moved = await mcp_call(
        server,
        "bulk_update_items",
        action="move",
        query={"is_task": True},
        project_id=str(project.id),
    )
    assert moved["applied"] == 3
    assert len((await mcp_call(server, "find_items", project_id=str(project.id)))["items"]) == 3

    due = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    dated = await mcp_call(server, "bulk_update_items", action="set_due", query={}, due=due)
    assert dated["applied"] == 3
    assert len((await mcp_call(server, "find_items", has_due=True))["items"]) == 3
    cleared = await mcp_call(server, "bulk_update_items", action="set_due", query={}, due=None)
    assert cleared["applied"] == 3
    assert (await mcp_call(server, "find_items", has_due=True))["items"] == []

    done = await mcp_call(server, "bulk_update_items", action="complete", query={"is_task": True})
    assert done["applied"] == 3
    assert (await mcp_call(server, "find_items", done=False))["items"] == []


async def test_bulk_apply_rejects_unknown_actions_and_bad_dates() -> None:
    server = await make_server(await make_service())
    with pytest.raises((McpToolError, ValueError)):
        await mcp_call(server, "bulk_update_items", action="explode", query={})
    with pytest.raises(McpToolError):
        await mcp_call(server, "bulk_update_items", action="set_due", query={}, due="not a date")


async def test_bulk_complete_skips_blocked_tasks_instead_of_failing() -> None:
    svc = await make_service()
    server = await make_server(svc)
    blocker = await add_item_via_service(svc, title="blocker", is_task=True)
    blocked = await add_item_via_service(svc, title="blocked", is_task=True)
    await svc.add_dependency(blocker_id=blocker["id"], blocked_id=blocked["id"])
    out = await mcp_call(
        server, "bulk_update_items", action="complete", query={"is_task": True, "limit": 10}
    )
    assert out["matched"] == 2
    assert out["applied"] + out["skipped"] == 2
    assert all(
        r["error"]["code"] == "blocked_by_dependencies" for r in out["results"] if not r["ok"]
    )


# --- agents ---------------------------------------------------------------------------------


async def test_agent_whoami_and_broadcast_with_no_peers() -> None:
    server = await make_server(await make_service())
    me = await mcp_call(server, "get_current_agent")
    assert me["registered"] is False
    await mcp_call(server, "register_agent", display_name="tester")
    me = await mcp_call(server, "get_current_agent")
    assert me["registered"] is True and me["display_name"] == "tester"
    out = await mcp_call(server, "broadcast_message", body="hello everyone")
    assert out == {"sent_to": [], "held": [], "skipped": {}}


async def test_agent_broadcast_rejects_an_empty_body() -> None:
    server = await make_server(await make_service())
    await mcp_call(server, "register_agent", display_name="tester")
    with pytest.raises(McpToolError):
        await mcp_call(server, "broadcast_message", body="")


# --- health ---------------------------------------------------------------------------------


async def test_list_sources_reports_the_database_and_the_server() -> None:
    # get_health and check_source_health folded into list_sources and get_source(live=true).
    server = await make_server(await make_service())
    names = await list_tool_names(server)
    assert "get_health" not in names and "check_source_health" not in names
    out = await mcp_call(server, "list_sources")
    assert out["database"] == "ok" and len(out["instance_id"]) > 8
    assert [s["name"] for s in out["items"]] == ["local"]


async def test_get_comments_tool_reads_a_local_items_kept_thread() -> None:
    svc = await make_service()
    server = await make_server(svc)
    item = await add_item_via_service(svc, title="note")
    out = await mcp_call(server, "list_comments", item_id=item["id"])
    assert out == {
        "kept": True,
        "items": [],
        "next_cursor": None,
        "limit": 50,
        "total": 0,
    }
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "list_comments", item_id="01NOSUCHITEM000000000000")
    assert err.value.code == "not_found"
    for both_or_neither in ({}, {"item_id": item["id"], "record_id": "r"}):
        with pytest.raises(McpToolError) as err:
            await mcp_call(server, "list_comments", **both_or_neither)
        assert err.value.code == "validation"
