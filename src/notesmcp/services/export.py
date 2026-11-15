"""A full export of the workspace."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.cache.unified import NO_LIMIT

_SECRET_FIELDS = {"raw_payload"}


def _clean(row: dict[str, Any]) -> dict[str, Any]:
    """Drop the stored source payload (it can carry upstream context) from exported rows."""
    return {k: v for k, v in row.items() if k not in _SECRET_FIELDS}


async def build_export(agg: AggregatorService) -> dict[str, Any]:
    """Items (archived too, with tag ids), projects, tags, dependencies, pins and priorities."""
    items = await agg.cache.find_item_rows(
        include_archived=True, include_snoozed=True, limit=NO_LIMIT
    )
    _, edges = await agg.cache.load_relationship_rows()
    tag_ids = await agg.cache.get_tag_ids_for_items([str(r["id"]) for r in items])
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "items": [{**_clean(r), "tag_ids": sorted(tag_ids.get(str(r["id"]), ()))} for r in items],
        "projects": [_clean(p) for p in await agg.cache.list_project_rows()],
        "tags": [_clean(t) for t in await agg.cache.list_tag_rows()],
        "dependencies": [list(edge) for edge in edges],
        "pinned": await agg.cache.list_pinned_ids(),
        "priorities": await agg.cache.get_priorities(),
    }


def export_filename() -> str:
    """Timestamped download name."""
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    return f"notesmcp-export-{stamp}.json"


def export_bytes(payload: dict[str, Any]) -> bytes:
    """Serialise the export for download."""
    return json.dumps(payload, default=str, indent=2).encode()
