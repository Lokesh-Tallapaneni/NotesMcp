"""The workspace export: one JSON document, streamed so memory stays flat at any size."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.clock import LocalDay

# Internal row fields that are not part of the export: the source payload can carry upstream
# context, and the assignee is exported once, in "assignees".
_LEFT_OUT = {"raw_payload", "local_assignee", "synced_assignee", "synced_assignee_id"}
# Items and records are read and encoded this many at a time.
EXPORT_PAGE = 500
# Bumped when sections are added; existing keys and their shapes never change.
EXPORT_VERSION = 3
# What the file holds, in order; the Settings page says the same.
SECTIONS = (
    "items",
    "projects",
    "tags",
    "dependencies",
    "links",
    "pinned",
    "priorities",
    "assignees",
    "project_updates",
    "saved_views",
    "plans",
    "repeat_rules",
    "project_targets",
    "project_stars",
    "project_people",
    "attachments",
    "agent_rules",
    "record_types",
    "record_type_versions",
    "records",
    "record_item_links",
    "comments",
)

_Pages = AsyncIterator[list[dict[str, Any]]]


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in _LEFT_OUT}


def export_filename(local_day: LocalDay) -> str:
    """Download name stamped with the date and time in the server's time zone."""
    stamp = local_day.now().strftime("%Y%m%d-%H%M%S")
    return f"notesmcp-export-{stamp}.json"


def export_bytes(value: Any) -> bytes:
    """One piece of the export as JSON (run in a worker thread: bodies can be large)."""
    return json.dumps(value, default=str).encode()


async def _encode(value: Any) -> bytes:
    return await asyncio.to_thread(export_bytes, value)


async def _item_pages(cache: UnifiedCache) -> _Pages:
    """Every item (archived and snoozed too) with its tag ids, oldest first, a page at a time."""
    after: tuple[str, str] | None = None
    while True:
        rows = await cache.find_item_rows(
            include_archived=True,
            include_snoozed=True,
            order_by="created",
            order="asc",
            limit=EXPORT_PAGE,
            after=after,
        )
        if not rows:
            return
        tags = await cache.get_tag_ids_for_items([str(r["id"]) for r in rows])
        yield [{**_clean(r), "tag_ids": sorted(tags.get(str(r["id"]), ()))} for r in rows]
        if len(rows) < EXPORT_PAGE:
            return
        after = (str(rows[-1]["created_at"]), str(rows[-1]["id"]))


async def _record_pages(cache: UnifiedCache) -> _Pages:
    """Every record of every type (archived too), oldest first, a page at a time."""
    after: tuple[str, str] | None = None
    while True:
        rows = await cache.list_all_records(limit=EXPORT_PAGE, after=after)
        if not rows:
            return
        yield rows
        if len(rows) < EXPORT_PAGE:
            return
        after = (str(rows[-1]["created_at"]), str(rows[-1]["id"]))


async def _comment_pages(cache: UnifiedCache) -> _Pages:
    """Every kept comment (on local items and records) that is not deleted, a page at a time."""
    after = ""
    while True:
        rows = await cache.list_all_kept_comments(after=after, limit=EXPORT_PAGE)
        if not rows:
            return
        yield [{k: v for k, v in dataclasses.asdict(c).items() if k != "deleted_at"} for c in rows]
        if len(rows) < EXPORT_PAGE:
            return
        after = rows[-1].id


_PAGED: dict[str, Callable[[UnifiedCache], _Pages]] = {
    "items": _item_pages,
    "records": _record_pages,
    "comments": _comment_pages,
}


async def _small_sections(cache: UnifiedCache) -> dict[str, Any]:
    """The unpaged sections, read before anything is sent so a failure is a plain error."""
    _, edges = await cache.list_relationship_rows()
    plans = await cache.get_plans()
    repeats = await cache.get_recurrences()
    return {
        "projects": [_clean(p) for p in await cache.list_project_rows()],
        "tags": [_clean(t) for t in await cache.list_tag_rows()],
        "dependencies": [list(edge) for edge in edges],
        "links": await cache.list_all_links(),
        "pinned": await cache.list_pinned_ids(),
        "priorities": await cache.get_priorities(),
        "assignees": [
            {"item_id": item_id, "assignee": name} for item_id, name in await cache.list_assignees()
        ],
        "project_updates": await cache.list_all_project_updates(),
        "saved_views": await cache.list_saved_views(),
        "plans": [{"item_id": item_id, **plans[item_id]} for item_id in sorted(plans)],
        "repeat_rules": [
            {"item_id": item_id, "rule": repeats[item_id]} for item_id in sorted(repeats)
        ],
        "project_targets": await cache.list_project_targets(),
        "project_stars": await cache.list_project_stars(),
        "project_people": await cache.list_all_local_people(),
        "attachments": await cache.list_all_attachments(),
        "agent_rules": await cache.agents.get_agent_rules(),
        "record_types": await cache.list_all_record_types(),
        "record_type_versions": await cache.list_all_type_versions(),
        "record_item_links": await cache.list_all_record_item_links(),
    }


async def _section(name: str, cache: UnifiedCache, small: dict[str, Any]) -> AsyncIterator[bytes]:
    if name not in _PAGED:
        yield await _encode(small[name])
        return
    yield b"["
    first = True
    async for page in _PAGED[name](cache):
        if page:
            yield (b"" if first else b", ") + (await _encode(page))[1:-1]
            first = False
    yield b"]"


async def export_chunks(agg: AggregatorService) -> AsyncGenerator[bytes]:
    """The export document in pieces: paged sections stream page by page, the rest in one go.

    Every section is read from one read snapshot, so the file shows a single point in time; the
    snapshot never blocks writers and is closed when the document ends or the stream is dropped.
    The small sections and the first page of items are read before the first piece is yielded, so
    the route can answer a plain error if they fail. A failure on a later page can only cut the
    transfer short (the client sees an incomplete download, never a complete file).
    """
    async with agg.cache.read_snapshot() as cache:
        small = await _small_sections(cache)
        items = _section("items", cache, small)
        opening = await anext(items) + await anext(items)
        stamp = datetime.now(UTC).isoformat()
        head = (
            b'{"exported_at": '
            + await _encode(stamp)
            + b', "export_version": '
            + await _encode(EXPORT_VERSION)
            + b', "items": '
        )
        yield head + opening
        async for piece in items:
            yield piece
        for name in SECTIONS[1:]:
            yield b", " + await _encode(name) + b": "
            async for piece in _section(name, cache, small):
                yield piece
        yield b"}"


async def build_export(agg: AggregatorService) -> dict[str, Any]:
    """The whole export as one dict (tests and small callers); the route streams instead."""
    chunks = [chunk async for chunk in export_chunks(agg)]
    parsed: dict[str, Any] = json.loads(b"".join(chunks))
    return parsed
