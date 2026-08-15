"""Tag CRUD and listing operations."""

from __future__ import annotations

from typing import Any

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.ids import as_item_id
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from notesmcp.operations.serialization import serialize_item
from notesmcp.registry import operation

WriteService = AggregatorService | ItemService


@operation(
    name="list_tags",
    description=(
        "List tags with their item counts. Returns "
        "{tags: [{name, item_count}, ...], truncated: bool} sorted by count desc. "
        "Capped at 200 tags; truncated=true when more exist. Example: pick the "
        "top 3 tags to feature on a dashboard → call list_tags, take the first "
        "three entries in the response."
    ),
)
async def list_tags(svc: WriteService) -> dict[str, Any]:
    """List tags with item counts, capped at 200."""
    tags = await svc.list_tags()
    truncated = len(tags) > 200
    all_items = await svc.find_items(
        ItemQuery(limit=10_000, include_archived=True, include_snoozed=True)
    )
    counts: dict[str, int] = {t.id: 0 for t in tags[:200]}
    for item in all_items:
        for tag_id in item.tag_ids:
            if tag_id in counts:
                counts[tag_id] += 1
    out: list[dict[str, Any]] = [{"name": t.name, "item_count": counts[t.id]} for t in tags[:200]]
    out.sort(key=lambda x: x["item_count"], reverse=True)
    return {"tags": out, "truncated": truncated}


@operation(
    name="add_tags",
    expose_as_mcp_tool=False,  # folded into update_item; HTTP route retained
    description=(
        "Add tags to an item. Names are normalized to lowercase dash-case. New "
        "tags are auto-created."
    ),
)
async def add_tags(
    svc: WriteService,
    item_id: str,
    tags: list[str],
) -> dict[str, Any]:
    """Add tags to ``item_id``."""
    return serialize_item(await svc.add_tags(as_item_id(item_id), list(tags)))


@operation(
    name="remove_tags",
    expose_as_mcp_tool=False,  # folded into update_item; HTTP route retained
    description="Remove tags from an item (by name).",
)
async def remove_tags(
    svc: WriteService,
    item_id: str,
    tags: list[str],
) -> dict[str, Any]:
    """Remove tags from ``item_id``."""
    return serialize_item(await svc.remove_tags(as_item_id(item_id), list(tags)))
