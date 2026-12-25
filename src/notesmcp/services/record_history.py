"""Type version history, the records a type currently breaks, and the log of rejected writes."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError
from notesmcp.security.scope import current_actor
from notesmcp.services._shared import require_project
from notesmcp.services.pagination import (
    Page,
    PageFields,
    clip_limit,
    keyset_page,
    query_fingerprint,
    read_after_id,
    read_record_cursor,
    record_cursor,
)
from notesmcp.services.record_reads import compact_records
from notesmcp.services.record_types import require_type

MAX_FAILURES = limits.MAX_RECORD_FAILURES
MAX_PAGE = limits.MAX_RECORD_HISTORY_PAGE


async def list_versions(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    *,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    cursor: str | None = None,
) -> Page[dict[str, Any]]:
    """Saved versions of a type, newest first, each with its one-sentence summary."""
    size = clip_limit(limit, MAX_PAGE)
    handle = await require_type(agg, project_id, type_name)
    type_id = handle.row["id"]
    query = query_fingerprint("record_versions", type_id)
    versions = await agg.cache.records.list_type_versions(
        type_id, before=read_after_id(cursor, query), limit=size + 1
    )
    page = keyset_page(versions, size, query, lambda v: int(v["version"]))
    return replace(page, total=await agg.cache.records.count_type_versions(type_id))


class RecordViolations(PageFields):
    items: list[dict[str, Any]]
    total: int


class RecordFailures(PageFields):
    items: list[dict[str, Any]]
    total: int


async def list_violations(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    *,
    rule: str | None = None,
    path: str | None = None,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    cursor: str | None = None,
) -> RecordViolations:
    """Records that break the type's current rules, with what each one breaks."""
    size = clip_limit(limit, MAX_PAGE)
    handle = await require_type(agg, project_id, type_name)
    query = query_fingerprint("record_violations", handle.row["id"], rule, path)
    # A keyset, not an offset: a record fixed meanwhile leaves the list without shifting a page.
    fetched, total = await agg.cache.records.list_violations(
        handle.row["id"],
        rule=rule,
        path=path,
        limit=size + 1,
        after=read_record_cursor(cursor, query),
    )
    stored = fetched[:size]
    found = await agg.cache.records.get_records_by_ids([str(item["record_id"]) for item in stored])
    by_id = {str(r["id"]): r for r in found}
    kept = [item for item in stored if str(item["record_id"]) in by_id]
    summaries = await compact_records(agg, handle, [by_id[str(i["record_id"])] for i in kept])
    rows = [
        {
            "id": item["record_id"],
            "version": item["version"],
            "errors": item["errors"],
            "detected_at": item["detected_at"],
            "summary": summary,
        }
        for item, summary in zip(kept, summaries, strict=True)
    ]
    return {
        "total": total,
        "limit": size,
        "next_cursor": _next(fetched, size, query, sort="sort_value", row_id="record_id"),
        "items": rows,
    }


def _signature(errors: Sequence[Mapping[str, Any]]) -> str:
    pairs = sorted({(str(e.get("path")), str(e.get("rule"))) for e in errors})
    return hashlib.sha1(json.dumps(pairs).encode()).hexdigest()[:16]


def _payload(values: Mapping[str, Any], record_id: str | None, upsert: bool) -> str:
    """The rejected input as JSON, or only its outline when it is too big to keep."""
    try:
        body = json.dumps(
            {"values": dict(values), "record_id": record_id, "upsert": upsert, "clipped": False},
            default=str,
        )
    except (TypeError, ValueError, RecursionError):
        body = ""
    if body and len(body.encode()) <= limits.MAX_RECORD_BYTES:
        return body
    return json.dumps(
        {
            "values": None,
            "record_id": record_id,
            "upsert": upsert,
            "clipped": True,
            "size": len(body),
        }
    )


async def log_failure(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    values: Mapping[str, Any],
    *,
    record_id: str | None,
    upsert: bool,
    errors: Sequence[Mapping[str, Any]],
    author: str,
) -> None:
    """Keep a rejected write (its input and every error) so it can be fixed and sent again."""
    try:
        handle = await require_type(agg, project_id, type_name)
    except NotFoundError:
        return
    actor = current_actor()
    # last_at is stored in UTC, so the cutoff is compared in UTC too.
    cutoff = agg.clock() - timedelta(days=agg.settings.records_failure_retention_days)
    async with agg.cache.transaction():
        await agg.cache.records.upsert_failure(
            project_id=project_id,
            type_name=handle.row["name"],
            signature=_signature(errors),
            author=author,
            actor_kind=actor.kind if actor is not None else "person",
            errors_json=json.dumps([dict(e) for e in errors]),
            payload_json=_payload(values, record_id, upsert),
        )
        await agg.cache.records.prune_failures(project_id, cutoff.isoformat(), MAX_FAILURES)


async def list_failures(
    agg: AggregatorService,
    project_id: str,
    type_name: str | None = None,
    *,
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    cursor: str | None = None,
) -> RecordFailures:
    """Recent rejected writes, newest first; the same mistake is one entry with a count."""
    size = clip_limit(limit, MAX_PAGE)
    query = query_fingerprint("record_failures", project_id, type_name)
    after = read_record_cursor(cursor, query)
    await require_project(agg, project_id)  # after the arguments, as every list checks them first
    # A keyset, not an offset: a rejected write logged meanwhile lands on top, repeating nothing.
    fetched, total = await agg.cache.records.list_failures(
        project_id, type_name, limit=size + 1, after=after
    )
    rows = fetched[:size]
    entries = [{key: value for key, value in row.items() if key != "signature"} for row in rows]
    return {
        "total": total,
        "limit": size,
        "next_cursor": _next(fetched, size, query, sort="last_at", row_id="id"),
        "items": entries,
    }


def _next(
    fetched: Sequence[Mapping[str, Any]], size: int, query: str, *, sort: str, row_id: str
) -> str | None:
    """The cursor after a page read ``size + 1`` rows deep: the last row shown, if more follow."""
    if len(fetched) <= size:
        return None
    last = fetched[size - 1]
    return record_cursor(str(last[sort]), str(last[row_id]), query)


async def dismiss_failure(agg: AggregatorService, failure_id: str) -> None:
    """Remove one logged failure, which takes write access to its project."""
    project_id = await agg.cache.records.get_failure_project(failure_id)
    if project_id is None:
        raise NotFoundError(f"failure not found: {failure_id}")
    await require_project(agg, project_id, "write")
    if not await agg.cache.records.delete_failure(failure_id):
        raise NotFoundError(f"failure not found: {failure_id}")
