"""bulk_apply honours query.limit, reports every applied id and skips held items one by one."""

from __future__ import annotations

import pytest

from notesmcp.security.scope import Actor, acting_as
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call

AGENT = Actor(prefix="nmk_agent", label="agent", scope="write")


async def _server_with(n: int):  # type: ignore[no-untyped-def]
    svc = await make_service()
    for i in range(n):
        await svc.add_item(title=f"t{i}", is_task=True)
    return svc, await make_server(svc)


async def test_query_limit_takes_only_the_first_matches() -> None:
    _, server = await _server_with(5)
    out = await mcp_call(
        server,
        "bulk_update_items",
        action="tag",
        query={"is_task": True, "limit": 2},
        add_tags=["x"],
    )
    assert out["matched"] == 2 and out["applied"] == 2 and len(out["results"]) == 2


async def test_without_a_limit_every_match_is_applied() -> None:
    _, server = await _server_with(5)
    out = await mcp_call(
        server, "bulk_update_items", action="tag", query={"is_task": True}, add_tags=["x"]
    )
    assert out["matched"] == 5 and sorted(r["id"] for r in out["results"] if r["ok"]) == sorted(
        i["id"] for i in (await mcp_call(server, "find_items", tags=["x"]))["items"]
    )


async def test_a_limit_above_the_cap_is_refused() -> None:
    _, server = await _server_with(1)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(
            server, "bulk_update_items", action="archive", query={"is_task": True, "limit": 5000}
        )
    assert ctx.value.code == "validation"


async def test_held_items_are_skipped_and_the_rest_still_apply() -> None:
    svc, _ = await _server_with(0)
    note = await svc.add_item(title="note", is_task=False)
    task = await svc.add_item(title="task", is_task=True)
    await svc.cache.agents.set_agent_rule("hold_deletes", True)
    from notesmcp.core.models import ItemQuery

    with acting_as(AGENT):
        result = await svc.bulk_archive(query=ItemQuery())
    assert result.matched == 2 and result.applied == 0 and result.skipped == 2
    assert {r.error for r in result.results} == {"held_by_rule"}
    assert {r.item_id for r in result.results} == {str(note.id), str(task.id)}


async def test_with_no_rule_the_agent_bulk_archive_applies() -> None:
    svc, _ = await _server_with(2)
    from notesmcp.core.models import ItemQuery

    with acting_as(AGENT):
        result = await svc.bulk_archive(query=ItemQuery())
    assert result.applied == 2 and result.skipped == 0
