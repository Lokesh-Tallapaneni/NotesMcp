"""MCP-layer tests for bulk_snooze / bulk_archive / bulk_tag tools."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.mcp_server.tools import build_tools
from tests.mcp_server._helpers import make_service

pytestmark = pytest.mark.asyncio


_BULK_RESULT_KEYS = {"matched", "applied", "skipped", "skipped_items", "duration_ms"}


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
    tools = build_tools(svc)

    until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    payload = await tools.bulk_snooze(query={"is_task": True, "done": False}, until=until)

    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 2
    assert payload["applied"] == 2
    assert payload["skipped"] == 0
    assert payload["skipped_items"] == []


async def test_bulk_archive_tool_response_keys() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")
    tools = build_tools(svc)

    payload = await tools.bulk_archive(query={"is_task": True, "done": False})
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 1
    assert payload["applied"] == 1
    assert isinstance(payload["duration_ms"], int)


async def test_bulk_tag_tool_signature_matches_schema() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")
    tools = build_tools(svc)

    payload = await tools.bulk_tag(
        query={"is_task": True, "done": False}, add=["urgent"], remove=[]
    )
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["applied"] == 1

    tag_row = await svc._cache.get_tag_by_name("urgent")
    assert tag_row is not None
