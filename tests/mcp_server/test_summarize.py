"""summarize: SQL group-by over a fixed corpus, one test per dimension plus the refusals."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.cache._types import utc_iso
from tests.mcp_server._helpers import (
    McpToolError,
    make_server,
    make_service,
    mcp_call,
)

pytestmark = pytest.mark.asyncio


async def _corpus():
    svc = await make_service()
    server = await make_server(svc)
    now = datetime.now(UTC)
    alpha = await svc.create_project(name="Alpha")
    beta = await svc.create_project(name="Beta")
    a = await svc.add_item(title="a", is_task=True, project_id=alpha.id, tags=["x"])
    b = await svc.add_item(title="b", is_task=True, project_id=alpha.id, tags=["x", "y"])
    c = await svc.add_item(title="c", is_task=True, project_id=beta.id)
    d = await svc.add_item(title="d", is_task=True)
    await svc.add_item(title="note", is_task=False, project_id=beta.id)
    # A fortnight apart so the two due dates fall in different calendar weeks on any weekday.
    await svc.set_due(a.id, now - timedelta(days=8))
    await svc.set_due(b.id, now + timedelta(days=8))
    await svc.add_dependency(a.id, c.id)
    await svc.mark_done(d.id)
    conn = svc.cache._require_conn()
    await conn.execute(
        "UPDATE items SET raw_payload = ? WHERE id = ?",
        (json.dumps({"assignee": {"displayName": "Priya"}}), str(b.id)),
    )
    return svc, server


def _rows(out: dict) -> dict[tuple[str, ...], dict]:
    return {tuple(r["group"]): r for r in out["rows"]}


async def test_by_project_counts_and_buckets_items_without_one() -> None:
    _, server = await _corpus()
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["project"]))
    assert rows[("Alpha",)]["count"] == 2 and rows[("Beta",)]["count"] == 2
    assert rows[("No project",)]["count"] == 1 and rows[("No project",)]["done"] == 1


async def test_by_status_classifies_done_overdue_waiting_open() -> None:
    _, server = await _corpus()
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["status"], is_task=True))
    assert {k[0]: v["count"] for k, v in rows.items()} == {
        "done": 1,
        "overdue": 1,
        "waiting": 1,
        "open": 1,
    }


async def test_by_assignee_has_an_unassigned_bucket() -> None:
    _, server = await _corpus()
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["assignee"]))
    assert rows[("Priya",)]["count"] == 1 and rows[("Unassigned",)]["count"] == 4


async def test_by_tag_counts_items_per_tag_and_those_without() -> None:
    _, server = await _corpus()
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["tag"]))
    assert rows[("x",)]["count"] == 2 and rows[("y",)]["count"] == 1
    assert rows[("No tag",)]["count"] == 3


async def test_by_due_week_has_a_no_due_date_bucket() -> None:
    _, server = await _corpus()
    out = await mcp_call(server, "summarize_items", group_by=["due_week"])
    labels = {r["group"][0] for r in out["rows"]}
    assert "No due date" in labels and len(labels) == 3


async def test_by_created_month_and_done_week() -> None:
    _, server = await _corpus()
    month = datetime.now(UTC).strftime("%Y-%m")
    created = _rows(await mcp_call(server, "summarize_items", group_by=["created_month"]))
    assert created[(month,)]["count"] == 5
    done = _rows(await mcp_call(server, "summarize_items", group_by=["done_week"]))
    assert done[("Not done",)]["count"] == 4


async def test_by_source_and_two_dimensions_together() -> None:
    _, server = await _corpus()
    by_source = _rows(await mcp_call(server, "summarize_items", group_by=["source"]))
    assert by_source[("local",)]["count"] == 5
    pair = _rows(
        await mcp_call(server, "summarize_items", group_by=["project", "status"], is_task=True)
    )
    assert pair[("Alpha", "overdue")]["count"] == 1
    assert pair[("Beta", "waiting")]["count"] == 1
    assert pair[("No project", "done")]["count"] == 1


async def test_summary_columns_overdue_and_waiting() -> None:
    _, server = await _corpus()
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["project"], is_task=True))
    assert rows[("Alpha",)]["overdue"] == 1 and rows[("Beta",)]["waiting"] == 1


async def test_archived_items_are_excluded() -> None:
    svc, server = await _corpus()
    (item,) = [i for i in await svc.find_items() if i.title == "note"]
    await svc.archive_item(item.id)
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["project"]))
    assert rows[("Beta",)]["count"] == 1


@pytest.mark.parametrize(
    "bad",
    [[], ["project", "status", "tag"], ["project", "project"], ["colour"]],
)
async def test_bad_dimensions_are_refused(bad: list[str]) -> None:
    _, server = await _corpus()
    with pytest.raises(McpToolError) as err:
        await mcp_call(server, "summarize_items", group_by=bad)
    assert err.value.code == "validation"


async def test_status_counts_what_the_lists_show_and_puts_notes_apart() -> None:
    # It once counted snoozed overdue tasks and overdue tasks in archived projects, and called
    # every note "open"; Today and Tasks hide the first two (D14) and a note has no task status.
    svc, server = await _corpus()
    now = datetime.now(UTC)
    old = await svc.create_project(name="Old")
    hidden = await svc.add_item(title="overdue, archived project", is_task=True, project_id=old.id)
    await svc.set_due(hidden.id, now - timedelta(days=3))
    await svc.archive_project(old.id)
    sleeping = await svc.add_item(title="overdue, snoozed", is_task=True)
    await svc.set_due(sleeping.id, now - timedelta(days=3))
    await svc.snooze(sleeping.id, now + timedelta(days=2))
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["status"]))
    assert {k[0]: v["count"] for k, v in rows.items()} == {
        "done": 1,
        "overdue": 1,
        "waiting": 1,
        "open": 1,
        "note": 1,
    }
    assert sum(v["overdue"] for v in rows.values()) == 1


async def test_an_overdue_task_that_waits_is_counted_once_as_overdue() -> None:
    # The waiting column also counted it, so the "overdue" group read 1 overdue and 1 waiting.
    svc, server = await _corpus()
    (late,) = [i for i in await svc.find_items() if i.title == "a"]
    blocker = await svc.add_item(title="blocker", is_task=True, project_id=late.project_id)
    await svc.add_dependency(blocker.id, late.id)
    rows = _rows(await mcp_call(server, "summarize_items", group_by=["status"], is_task=True))
    assert rows[("overdue",)]["waiting"] == 0
    assert sum(v["waiting"] for v in rows.values()) == rows[("waiting",)]["count"]


async def test_same_named_projects_are_separate_rows_with_their_ids_as_keys() -> None:
    # Two "API" projects under different parents once merged into one row.
    svc = await make_service()
    server = await make_server(svc)
    data, web = await svc.create_project(name="Data"), await svc.create_project(name="Web")
    one = await svc.create_project(name="API", parent_id=data.id)
    two = await svc.create_project(name="API", parent_id=web.id)
    await svc.add_item(title="a", is_task=True, project_id=one.id)
    await svc.add_item(title="b", is_task=True, project_id=two.id)
    await svc.add_item(title="c", is_task=True, project_id=two.id)
    await svc.add_item(title="d", is_task=True)
    out = await mcp_call(server, "summarize_items", group_by=["project"])
    rows = sorted((r["group"][0], r["keys"][0], r["count"]) for r in out["rows"])
    assert rows == sorted([("API", str(one.id), 1), ("API", str(two.id), 2), ("No project", "", 1)])


async def test_keys_name_what_each_label_stands_for() -> None:
    _, server = await _corpus()
    out = await mcp_call(server, "summarize_items", group_by=["due_week", "source"])
    keys = {tuple(r["group"]): r["keys"] for r in out["rows"]}
    for (week, source), (week_key, source_key) in keys.items():
        assert source_key == source
        assert week_key == ("none" if week == "No due date" else week)


async def _days_corpus():
    svc = await make_service()
    server = await make_server(svc)
    fresh = await svc.add_item(title="fresh", is_task=True)
    old = await svc.add_item(title="old", is_task=True)
    await svc.mark_done(fresh.id)
    long_ago = utc_iso(datetime.now(UTC) - timedelta(days=20))
    conn = svc.cache._require_conn()
    await conn.execute(
        "UPDATE items SET created_at = ?, done_at = NULL, done = 0 WHERE id = ?",
        (long_ago, str(old.id)),
    )
    return svc, server


async def test_created_and_done_per_day_over_a_window() -> None:
    # get_stats' daily series, from the one counting tool.
    svc, server = await _days_corpus()
    today = svc.local_day.today().isoformat()
    created = await mcp_call(server, "summarize_items", group_by=["created_day"], days=14)
    assert [(r["keys"][0], r["count"]) for r in created["rows"]] == [(today, 1)]
    done = await mcp_call(server, "summarize_items", group_by=["done_day"], days=14)
    assert [(r["group"][0], r["count"]) for r in done["rows"]] == [(today, 1)]
    every_day = _rows(await mcp_call(server, "summarize_items", group_by=["created_day"]))
    assert sum(r["count"] for r in every_day.values()) == 2


@pytest.mark.parametrize(
    "arguments",
    [{"group_by": ["project"], "days": 7}, {"group_by": ["created_day"], "days": 0}],
    ids=["no-day-dimension", "zero-days"],
)
async def test_a_days_window_is_checked(arguments: dict) -> None:
    _, server = await _days_corpus()
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "summarize_items", **arguments)
    assert ctx.value.code == "validation" and "days" in ctx.value.message
