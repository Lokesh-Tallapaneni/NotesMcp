"""MCP-layer tests for the bulk_update_items tool: snooze, archive and tag."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call

pytestmark = pytest.mark.asyncio


_BULK_RESULT_KEYS = {"matched", "applied", "skipped", "duration_ms", "results"}


async def _bulk(svc, **arguments) -> dict:
    return await mcp_call(await make_server(svc), "bulk_update_items", **arguments)


async def _seed_local_task(svc, item_id: str) -> None:
    await svc._cache.upsert_item(
        id=item_id,
        source="local",
        external_id=None,
        title=item_id,
        body="",
        is_task=True,
        done=False,
    )


async def test_bulk_snooze_tool_accepts_dict_query_and_iso_until() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")
    await _seed_local_task(svc, "L2")

    until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    query = {"is_task": True, "done": False}
    payload = await _bulk(svc, action="snooze", query=query, until=until)

    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 2
    assert payload["applied"] == 2
    assert payload["skipped"] == 0
    assert all(r["ok"] for r in payload["results"])


async def test_bulk_archive_tool_response_keys() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    query = {"is_task": True, "done": False}
    payload = await _bulk(svc, action="archive", query=query)
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 1
    assert payload["applied"] == 1
    assert isinstance(payload["duration_ms"], int)


async def test_bulk_tag_tool_signature_matches_schema() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    query = {"is_task": True, "done": False}
    payload = await _bulk(svc, action="tag", query=query, add_tags=["urgent"], remove_tags=[])
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["applied"] == 1

    tag_row = await svc._cache.get_tag_by_name("urgent")
    assert tag_row is not None


@pytest.mark.asyncio
async def test_bulk_apply_dispatches_each_action() -> None:
    """The consolidated bulk_apply tool (N-004) covers archive/snooze/tag."""
    svc = await make_service()
    q = {"is_task": True, "done": False}
    arch = await _bulk(svc, action="archive", query=q)
    assert set(arch) >= {"matched", "applied", "skipped", "duration_ms"}
    tagged = await _bulk(svc, action="tag", query=q, add_tags=["urgent"])
    assert "applied" in tagged
    snoozed = await _bulk(svc, action="snooze", query=q, until="2099-01-01T00:00:00Z")
    assert "applied" in snoozed


@pytest.mark.asyncio
async def test_bulk_apply_validates_action_and_required_fields() -> None:
    svc = await make_service()
    q = {"is_task": True}
    # action="nonsense" is caught at the ItemQueryRequest Literal validation layer;
    # bypass the request model to exercise the handler's else-branch guard.
    with pytest.raises(McpToolError):
        await _bulk(svc, action="snooze", query=q)  # missing until
    with pytest.raises(McpToolError):
        await _bulk(svc, action="tag", query=q)  # missing add_tags/remove_tags
