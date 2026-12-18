"""Today and Review page each bucket with its own cursor (audit P2-23 item 7)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from notesmcp.aggregator import views
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call

LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)


async def _server_with_tasks(n: int, **fields: Any):  # type: ignore[no-untyped-def]
    svc = await make_service()
    for i in range(n):
        await svc.add_item(title=f"task {i}", is_task=True, **fields)
    return await make_server(svc)


async def _all_pages(server: Any, tool: str, bucket: str, **args: Any) -> list[str]:
    first = await mcp_call(server, tool, limit=2, **args)
    titles = [i["title"] for i in first[bucket]]
    cursor = first["next_cursor"][bucket]
    while cursor is not None:
        page = await mcp_call(server, tool, limit=2, bucket=bucket, cursor=cursor, **args)
        assert set(page["totals"]) == {bucket}
        titles += [i["title"] for i in page[bucket]]
        cursor = page["next_cursor"][bucket]
    return titles


async def test_review_pages_a_bucket_past_the_fetch_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(views, "REVIEW_BUCKET_LIMIT", 3)
    server = await _server_with_tasks(5)
    titles = await _all_pages(server, "get_review", "created", since="2000-01-01")
    assert sorted(titles) == [f"task {i}" for i in range(5)]
    assert len(set(titles)) == 5


async def test_today_pages_a_bucket_and_the_last_page_has_no_cursor() -> None:
    server = await _server_with_tasks(5, due_at=LONG_AGO)
    titles = await _all_pages(server, "get_agent_context", "overdue")
    assert sorted(titles) == [f"task {i}" for i in range(5)]
    assert len(set(titles)) == 5


async def test_a_whole_bucket_has_no_cursor() -> None:
    server = await _server_with_tasks(2, due_at=LONG_AGO)
    out = await mcp_call(server, "get_agent_context")
    assert out["next_cursor"]["overdue"] is None and out["truncated"]["overdue"] is False


async def test_a_bucket_page_answers_only_that_bucket() -> None:
    server = await _server_with_tasks(3, due_at=LONG_AGO)
    out = await mcp_call(server, "get_agent_context", bucket="overdue", limit=1)
    assert len(out["overdue"]) == 1 and out["due_today"] == []
    assert set(out["truncated"]) == {"overdue"}


async def test_a_task_added_between_pages_does_not_repeat_a_row() -> None:
    svc = await make_service()
    for i in range(5):
        await svc.add_item(title=f"task {i}", is_task=True, due_at=LONG_AGO + timedelta(days=i))
    server = await make_server(svc)
    first = await mcp_call(server, "get_agent_context", limit=2)
    # Due before every other task, so it sorts ahead of the rows already read.
    await svc.add_item(title="earliest", is_task=True, due_at=LONG_AGO - timedelta(days=1))
    cursor = first["next_cursor"]["overdue"]
    rest = await mcp_call(server, "get_agent_context", bucket="overdue", cursor=cursor, limit=10)
    titles = [i["title"] for i in (*first["overdue"], *rest["overdue"])]
    assert titles == [f"task {i}" for i in range(5)]
    assert rest["totals"]["overdue"] == 6


async def test_an_edit_between_pages_neither_repeats_nor_skips_the_other_rows() -> None:
    svc = await make_service()
    ids = [str((await svc.add_item(title=f"task {i}", is_task=True)).id) for i in range(5)]
    server = await make_server(svc)
    first = await mcp_call(server, "get_review", since="2000-01-01", limit=2)
    # still_open lists the most recently updated first: editing the oldest moves it to the top.
    await svc.update_item(ids[0], title="task 0 edited")
    rest = await mcp_call(
        server,
        "get_review",
        since="2000-01-01",
        bucket="still_open",
        cursor=first["next_cursor"]["still_open"],
        limit=10,
    )
    titles = [i["title"] for i in (*first["still_open"], *rest["still_open"])]
    assert titles == ["task 4", "task 3", "task 2", "task 1"]


@pytest.mark.parametrize(
    ("args", "field"),
    [
        ({"bucket": "nope"}, "bucket"),
        ({"cursor": "from-somewhere"}, "bucket"),
        ({"bucket": "due_today", "cursor": "not-a-cursor"}, "cursor"),
    ],
)
async def test_a_bad_bucket_or_cursor_is_refused(args: dict[str, str], field: str) -> None:
    server = await _server_with_tasks(1)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "get_agent_context", **args)
    assert ctx.value.code == "validation" and field in str(ctx.value)


async def test_a_cursor_from_one_bucket_does_not_resume_another() -> None:
    server = await _server_with_tasks(3, due_at=LONG_AGO)
    cursor = (await mcp_call(server, "get_agent_context", limit=1))["next_cursor"]["overdue"]
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "get_agent_context", bucket="due_today", cursor=cursor)
    assert ctx.value.code == "validation"


async def test_a_review_cursor_belongs_to_its_since_date(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(views, "REVIEW_BUCKET_LIMIT", 3)
    server = await _server_with_tasks(5)
    first = await mcp_call(server, "get_review", since="2000-01-01", limit=2)
    cursor = first["next_cursor"]["created"]
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(
            server, "get_review", since="2001-01-01", bucket="created", cursor=cursor, limit=2
        )
    assert ctx.value.code == "validation"
