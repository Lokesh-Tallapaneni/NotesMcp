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
