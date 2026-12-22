"""list_tags returns ids; find_items refuses unknown tags, projects and limits loudly."""

from __future__ import annotations

import pytest

from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call


async def _server():  # type: ignore[no-untyped-def]
    server = await make_server(await make_service())
    await mcp_call(server, "create_item", title="tagged", tags=["work"])
    await mcp_call(server, "create_item", title="plain")
    return server


async def test_list_tags_returns_ids_that_find_items_accepts() -> None:
    server = await _server()
    tags = (await mcp_call(server, "list_tags"))["items"]
    work = next(t for t in tags if t["name"] == "work")
    out = await mcp_call(server, "find_items", tag_ids=[work["id"]])
    assert [i["title"] for i in out["items"]] == ["tagged"]


async def test_find_items_accepts_tag_names() -> None:
    server = await _server()
    out = await mcp_call(server, "find_items", tags=["work"])
    assert [i["title"] for i in out["items"]] == ["tagged"]


@pytest.mark.parametrize(
    "arguments",
    [{"tag_ids": ["work"]}, {"tags": ["nope"]}, {"project_id": "01HZZZZZZZZZZZZZZZZZZZZZZZ"}],
)
async def test_unknown_tags_and_projects_are_not_found(arguments: dict[str, object]) -> None:
    server = await _server()
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "find_items", **arguments)
    assert ctx.value.code == "not_found"


async def test_a_tag_name_passed_as_an_id_gets_a_hint() -> None:
    server = await _server()
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "find_items", tag_ids=["work"])
    assert "pass it in tags" in ctx.value.message


@pytest.mark.parametrize("limit", [0, -1])
async def test_a_limit_below_one_is_a_validation_error(limit: int) -> None:
    server = await _server()
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "find_items", limit=limit)
    assert ctx.value.code == "validation"


async def test_a_limit_of_one_returns_one_item() -> None:
    server = await _server()
    out = await mcp_call(server, "find_items", limit=1)
    assert len(out["items"]) == 1 and out["next_cursor"] is not None and out["limit"] == 1


async def test_due_before_today_matches_the_today_overdue_bucket() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    svc = await make_service()
    server = await make_server(svc)
    await svc.add_item(title="late", is_task=True, due_at=now - timedelta(days=1, hours=1))
    await svc.add_item(
        title="later today",
        is_task=True,
        due_at=svc.local_day.start_of(svc.local_day.today()) + timedelta(hours=1),
    )
    found = await mcp_call(server, "find_items", due_before="today", is_task=True)
    today = await mcp_call(server, "get_agent_context")
    assert [i["title"] for i in found["items"]] == [i["title"] for i in today["overdue"]]
    assert [i["title"] for i in found["items"]] == ["late"]
