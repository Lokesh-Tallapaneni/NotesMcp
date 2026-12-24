"""Open-task lists read due order from an index, not a sort of every match (audit P2-15)."""

from __future__ import annotations

from notesmcp.services.tasks import tasks_view
from notesmcp.services.today import today_view
from tests.databases import SQLITE_QUERY_PLAN
from tests.mcp_server._helpers import make_service

_DUE_ORDER = "ORDER BY COALESCE(julianday(due_at), 0)"


@SQLITE_QUERY_PLAN
async def test_due_ordered_task_lists_do_not_sort_in_a_temporary_tree() -> None:
    svc = await make_service()
    for n in range(5):
        await svc.add_item(title=f"task {n}", is_task=True)
    conn = svc.cache._require_conn()
    queries: list[str] = []
    await conn.set_trace_callback(queries.append)
    await tasks_view(svc)
    await today_view(svc)
    await conn.set_trace_callback(None)
    due_ordered = [q for q in queries if _DUE_ORDER in q and q.lstrip().startswith("SELECT")]
    assert len(due_ordered) >= 3
    sorted_in_memory = []
    for query in due_ordered:
        plan = [
            row[3] for row in await (await conn.execute("EXPLAIN QUERY PLAN " + query)).fetchall()
        ]
        if any("TEMP B-TREE FOR ORDER BY" in step for step in plan):
            sorted_in_memory.append(" ".join(query.split())[-160:])
    assert sorted_in_memory == []
    await svc.cache.close()


async def test_an_impossible_date_in_old_data_is_stored_on_every_backend() -> None:
    """Old rows may hold text that only looks like a date (31 February), as a SQLite file that
    `notesmcp db copy` moves to Postgres does. The indexes over julianday() must not make Postgres
    refuse the row: SQLite keeps it, and julianday() reads it as no date on Postgres."""
    svc = await make_service()
    try:
        item = await svc.add_item(title="old row", is_task=True)
        for column in ("due_at", "snoozed_until"):
            async with svc.cache.connect() as conn:
                await conn.execute(
                    f"UPDATE items SET {column} = ? WHERE id = ?",
                    ("2026-02-31T10:00:00+00:00", str(item.id)),
                )
            row = await svc.cache.get_item_row(str(item.id))
            assert row is not None and row[column] == "2026-02-31T10:00:00+00:00"
    finally:
        await svc.cache.close()
