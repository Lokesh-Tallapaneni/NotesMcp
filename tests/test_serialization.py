"""Unit tests for the relocated serialization helpers.

The integration paths (mcp_server tools, operations, web routes) cover the
serializers end-to-end; these tests pin the wire-format details that are
easy to break in a one-line change (None-handling, parsed dates, source
extraction).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.service import BulkItemResult, BulkResult
from notesmcp.aggregator.source_card import SourceCard
from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import ValidationError
from notesmcp.providers.contract import SyncResult
from notesmcp.services.agent_context import AgentContext, AgentContextCounts
from notesmcp.web.schemas import ItemQueryRequest
from notesmcp.web.serialization import (
    serialize_agent_context,
    serialize_bulk_result,
    serialize_source_card,
    serialize_sync_result,
)


def _to_domain(payload: dict) -> tuple:
    return ItemQueryRequest(**payload).to_domain(LocalDay())


def _empty_counts() -> AgentContextCounts:
    return AgentContextCounts(
        overdue=0,
        due_today=0,
        inbox=0,
        assigned_to_me=0,
        stale=0,
        sources_healthy=0,
        sources_amber=0,
        sources_red=0,
        sources_grey=0,
    )


def test_serialize_source_card_with_last_sync_at() -> None:
    when = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    card = SourceCard(
        name="github",
        identity="octocat",
        is_remote=True,
        items_total=4,
        assigned_to_me=2,
        last_sync_at=when,
        last_sync_age_secs=30,
        state="ok",
        error=None,
    )
    out = serialize_source_card(card).model_dump(mode="json")
    assert out == {
        "name": "github",
        "identity": "octocat",
        "is_remote": True,
        "items_total": 4,
        "assigned_to_me": 2,
        "last_sync_at": when.isoformat(),
        "last_sync_age_secs": 30,
        "state": "ok",
        "error": None,
        "warnings": [],
        "title": "GitHub",
        "short_code": "GH",
        "hide_ref": False,
        "ratelimit_remaining": None,
        "ratelimit_resets_at": None,
        "next_retry_after": None,
        "live": None,
    }


def test_serialize_source_card_none_last_sync_at_emits_null() -> None:
    card = SourceCard(
        name="todoist",
        identity="-",
        is_remote=True,
        items_total=0,
        assigned_to_me=0,
        last_sync_at=None,
        last_sync_age_secs=None,
        state="never_synced",
        error="not_configured",
    )
    out = serialize_source_card(card).model_dump(mode="json")
    assert out["last_sync_at"] is None
    assert out["last_sync_age_secs"] is None
    assert out["error"] == "not_configured"
    assert out["state"] == "never_synced" and "health" not in out and "unconfigured" not in out


def test_serialize_sync_result_passthrough() -> None:
    result = SyncResult(
        items_upserted=3,
        items_deleted=1,
        duration_ms=42,
        outcome="ok",
        error=None,
    )
    assert serialize_sync_result(result).model_dump() == {
        "items_upserted": 3,
        "items_deleted": 1,
        "duration_ms": 42,
        "outcome": "ok",
        "error": None,
    }


def test_serialize_bulk_result_shape() -> None:
    result = BulkResult(
        matched=2,
        applied=1,
        skipped=1,
        duration_ms=7,
        results=(
            BulkItemResult(item_id="41", source="local", ok=True, previous={"archived": False}),
            BulkItemResult(
                item_id="42", source="github", ok=False, error="read_only", message="read only"
            ),
        ),
    )
    out = serialize_bulk_result(result).model_dump()
    assert out["matched"] == 2
    assert out["applied"] == 1
    assert out["skipped"] == 1
    assert out["duration_ms"] == 7
    assert out["results"] == [
        {"id": "41", "source": "local", "ok": True, "error": None, "previous": {"archived": False}},
        {
            "id": "42",
            "source": "github",
            "ok": False,
            "error": {"code": "read_only", "message": "read only"},
            "previous": None,
        },
    ]


async def test_serialize_agent_context_empty() -> None:
    ctx = AgentContext(
        generated_at="2026-06-19T00:00:00+00:00",
        overdue=(),
        due_today=(),
        planned_today=(),
        snoozed_waking_today=(),
        recently_done=(),
        inbox=(),
        assigned_to_me=(),
        stale=(),
        sources=(),
        counts=_empty_counts(),
        truncated={},
        totals={},
        next_cursor={},
    )
    # Empty buckets need no tag or pin lookup, so no service is needed.
    out = (await serialize_agent_context(None, ctx)).model_dump()  # type: ignore[arg-type]
    assert out["generated_at"] == "2026-06-19T00:00:00+00:00"
    assert out["sources"] == []
    assert out["overdue"] == []
    assert out["partial"] is False
    assert out["counts"]["overdue"] == 0
    assert out["counts"]["sources_grey"] == 0


def test_item_query_request_defaults_match_prior_query_from_dict() -> None:
    query, source = _to_domain({})
    assert source is None
    assert query.project_id is None
    assert query.tag_ids == frozenset()
    assert query.is_task is None
    assert query.done is None
    assert query.due_before is None
    assert query.due_after is None
    assert query.include_snoozed is False
    assert query.include_archived is False
    assert query.ready_only is False
    assert query.limit == 100
    assert query.offset == 0
    assert query.order_by == "updated"
    assert query.order == "desc"


def test_item_query_request_extracts_source_separately() -> None:
    query, source = _to_domain({"source": "github", "project_id": "p1", "limit": 10})
    assert source == "github"
    assert query.project_id == "p1"
    assert query.limit == 10


def test_item_query_request_parses_due_before_via_parse_when() -> None:
    query, _ = _to_domain({"due_before": "2026-06-19T00:00:00+00:00"})
    assert query.due_before == datetime(2026, 6, 19, tzinfo=UTC)


def test_item_query_request_tag_ids_to_frozenset() -> None:
    query, _ = _to_domain({"tag_ids": ["a", "b", "a"]})
    assert query.tag_ids == frozenset({"a", "b"})


def test_item_query_request_rejects_unknown_order_by() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _to_domain({"order_by": "priority"})
    assert exc_info.value.field == "order_by"
    assert "priority" in exc_info.value.reason


def test_item_query_request_rejects_unknown_order() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _to_domain({"order": "sideways"})
    assert exc_info.value.field == "order"
    assert "sideways" in exc_info.value.reason


def test_item_query_request_accepts_all_documented_order_by_values() -> None:
    for value in ("created", "updated", "due", "title"):
        query, _ = _to_domain({"order_by": value})
        assert query.order_by == value
