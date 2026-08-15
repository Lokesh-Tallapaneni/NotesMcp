"""MCP-layer tests for bulk_snooze / bulk_archive / bulk_tag operations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.operations.bulk import bulk_archive, bulk_snooze, bulk_tag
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

    until = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    payload = await bulk_snooze(svc, query={"is_task": True, "done": False}, until=until)

    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 2
    assert payload["applied"] == 2
    assert payload["skipped"] == 0
    assert payload["skipped_items"] == []


async def test_bulk_archive_tool_response_keys() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    payload = await bulk_archive(svc, query={"is_task": True, "done": False})
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 1
    assert payload["applied"] == 1
    assert isinstance(payload["duration_ms"], int)


async def test_bulk_tag_tool_signature_matches_schema() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    payload = await bulk_tag(svc, query={"is_task": True, "done": False}, add=["urgent"], remove=[])
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["applied"] == 1

    tag_row = await svc._cache.get_tag_by_name("urgent")
    assert tag_row is not None


@pytest.mark.asyncio
async def test_bulk_apply_dispatches_each_action() -> None:
    """The consolidated bulk_apply tool (N-004) covers archive/snooze/tag."""
    from notesmcp.operations.bulk import bulk_apply

    svc = await make_service()
    q = {"is_task": True, "done": False}
    arch = await bulk_apply(svc, action="archive", query=q)
    assert set(arch) >= {"matched", "applied", "skipped", "duration_ms"}
    tagged = await bulk_apply(svc, action="tag", query=q, add=["urgent"])
    assert "applied" in tagged
    snoozed = await bulk_apply(svc, action="snooze", query=q, until="2099-01-01T00:00:00Z")
    assert "applied" in snoozed


@pytest.mark.asyncio
async def test_bulk_apply_validates_action_and_required_fields() -> None:
    from notesmcp.core.errors import ValidationError
    from notesmcp.operations.bulk import bulk_apply

    svc = await make_service()
    q = {"is_task": True}
    with pytest.raises(ValidationError):
        await bulk_apply(svc, action="nonsense", query=q)
    with pytest.raises(ValidationError):
        await bulk_apply(svc, action="snooze", query=q)  # missing until
    with pytest.raises(ValidationError):
        await bulk_apply(svc, action="tag", query=q)  # missing add/remove
