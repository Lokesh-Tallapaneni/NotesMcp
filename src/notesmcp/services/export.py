"""The workspace export: one JSON document, streamed so memory stays flat at any size."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService

# Internal row fields that are not part of the export: the source payload can carry upstream
# context, and the assignee is exported once, in "assignees".
_LEFT_OUT = {"raw_payload", "local_assignee"}
# Items are read and encoded this many at a time.
EXPORT_PAGE = 500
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
)


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k not in _LEFT_OUT}


def export_filename() -> str:
    """Timestamped download name."""
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"notesmcp-export-{stamp}.json"


def export_bytes(value: Any) -> bytes:
    """One piece of the export as JSON (run in a worker thread: bodies can be large)."""
    return json.dumps(value, default=str).encode()


async def _encode(value: Any) -> bytes:
    return await asyncio.to_thread(export_bytes, value)


async def _item_pages(agg: AggregatorService) -> AsyncIterator[list[dict[str, Any]]]:
    """Every item (archived and snoozed too) with its tag ids, oldest first, a page at a time."""
    after: tuple[str, str] | None = None
    while True:
        rows = await agg.cache.find_item_rows(
            include_archived=True,
            include_snoozed=True,
            order_by="created",
            order="asc",
            limit=EXPORT_PAGE,
            after=after,
        )
        if not rows:
            return
        tags = await agg.cache.get_tag_ids_for_items([str(r["id"]) for r in rows])
        yield [{**_clean(r), "tag_ids": sorted(tags.get(str(r["id"]), ()))} for r in rows]
        if len(rows) < EXPORT_PAGE:
            return
        after = (str(rows[-1]["created_at"]), str(rows[-1]["id"]))


async def _small_sections(agg: AggregatorService) -> dict[str, Any]:
    """Everything but the items, read before anything is sent so a failure here is a plain error."""
    _, edges = await agg.cache.load_relationship_rows()
    return {
        "projects": [_clean(p) for p in await agg.cache.list_project_rows()],
        "tags": [_clean(t) for t in await agg.cache.list_tag_rows()],
        "dependencies": [list(edge) for edge in edges],
        "links": await agg.cache.list_all_links(),
        "pinned": await agg.cache.list_pinned_ids(),
        "priorities": await agg.cache.get_priorities(),
        "assignees": [
            {"item_id": item_id, "assignee": name}
            for item_id, name in await agg.cache.all_assignees()
        ],
        "project_updates": await agg.cache.list_all_project_updates(),
        "saved_views": await agg.cache.list_saved_views(),
    }


async def export_chunks(agg: AggregatorService) -> AsyncIterator[bytes]:
    """The export document in pieces: items stream page by page, the small sections follow.

    The small sections and the first page of items are read before the first piece is yielded, so
    the route can answer a plain error if they fail. A failure on a later page of items can only
    cut the transfer short (the client sees an incomplete download, never a complete file).
    """
    rest = await _small_sections(agg)
    pages = _item_pages(agg)
    first_page: list[dict[str, Any]] = await anext(pages, [])
    stamp = datetime.now(UTC).isoformat()
    head = b'{"exported_at": ' + await _encode(stamp) + b', "items": ['
    yield head + (await _encode(first_page))[1:-1]
    async for page in pages:
        yield b", " + (await _encode(page))[1:-1]
    yield b"]"
    for name in SECTIONS[1:]:
        yield b", " + await _encode(name) + b": " + await _encode(rest[name])
    yield b"}"


async def build_export(agg: AggregatorService) -> dict[str, Any]:
    """The whole export as one dict (tests and small callers); the route streams instead."""
    chunks = [chunk async for chunk in export_chunks(agg)]
    parsed: dict[str, Any] = json.loads(b"".join(chunks))
    return parsed
