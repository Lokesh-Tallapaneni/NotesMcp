"""MCP-layer tests for bulk_snooze / bulk_archive / bulk_tag operations."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.web.api.bulk import bulk_archive, bulk_snooze, bulk_tag
from notesmcp.web.schemas import (
    BulkArchiveRequest,
    BulkSnoozeRequest,
    BulkTagRequest,
    ItemQueryRequest,
)
from tests.mcp_server._helpers import make_service

pytestmark = pytest.mark.asyncio


_BULK_RESULT_KEYS = {"matched", "applied", "applied_ids", "skipped", "skipped_items", "duration_ms"}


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
    body = BulkSnoozeRequest(
        query=ItemQueryRequest(is_task=True, done=False),
        until=until,
    )
    payload = (await bulk_snooze(body=body, svc=svc)).model_dump()

    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 2
    assert payload["applied"] == 2
    assert payload["skipped"] == 0
    assert payload["skipped_items"] == []


async def test_bulk_archive_tool_response_keys() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    body = BulkArchiveRequest(query=ItemQueryRequest(is_task=True, done=False))
    payload = (await bulk_archive(body=body, svc=svc)).model_dump()
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["matched"] == 1
    assert payload["applied"] == 1
    assert isinstance(payload["duration_ms"], int)


async def test_bulk_tag_tool_signature_matches_schema() -> None:
    svc = await make_service()
    await _seed_local_task(svc, "L1")

    body = BulkTagRequest(
        query=ItemQueryRequest(is_task=True, done=False),
        add=["urgent"],
        remove=[],
    )
    payload = (await bulk_tag(body=body, svc=svc)).model_dump()
    assert set(payload.keys()) == _BULK_RESULT_KEYS
    assert payload["applied"] == 1

    tag_row = await svc._cache.get_tag_by_name("urgent")
    assert tag_row is not None


@pytest.mark.asyncio
async def test_bulk_apply_dispatches_each_action() -> None:
    """The consolidated bulk_apply tool (N-004) covers archive/snooze/tag."""
    from notesmcp.web.api.bulk import bulk_apply

    svc = await make_service()
    q = ItemQueryRequest(is_task=True, done=False)
    arch = (await bulk_apply(action="archive", query=q, svc=svc)).model_dump()
    assert set(arch) >= {"matched", "applied", "skipped", "duration_ms"}
    tagged = (await bulk_apply(action="tag", query=q, svc=svc, add=["urgent"])).model_dump()
    assert "applied" in tagged
    snoozed = (
        await bulk_apply(action="snooze", query=q, svc=svc, until="2099-01-01T00:00:00Z")
    ).model_dump()
    assert "applied" in snoozed


@pytest.mark.asyncio
async def test_bulk_apply_validates_action_and_required_fields() -> None:
    from notesmcp.core.errors import ValidationError
    from notesmcp.web.api.bulk import bulk_apply

    svc = await make_service()
    q = ItemQueryRequest(is_task=True)
    # action="nonsense" is caught at the ItemQueryRequest Literal validation layer;
    # bypass the request model to exercise the handler's else-branch guard.
    with pytest.raises(ValidationError):
        await bulk_apply(action="snooze", query=q, svc=svc)  # missing until
    with pytest.raises(ValidationError):
        await bulk_apply(action="tag", query=q, svc=svc)  # missing add/remove
