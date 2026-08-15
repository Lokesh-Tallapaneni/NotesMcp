"""Cross-source item linking operations."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import Body

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import DEFAULT_LINK_TYPE, LinkType
from notesmcp.registry import operation


def _parse_link_type(raw: str | None) -> LinkType:
    """Coerce wire-format string into a LinkType; raise ValidationError on miss."""
    if raw is None or raw == "":
        return DEFAULT_LINK_TYPE
    try:
        return LinkType(raw)
    except ValueError as e:
        raise ValidationError(field="link_type", reason=f"unknown link_type: {raw!r}") from e


@operation(
    name="link_items",
    description=(
        "Link two items together so they show up as related on each other's pages. "
        "Use when a Notion design, a GitHub PR, and a Todoist task are about the same "
        "piece of work. link_type is one of related_to, implements, references, "
        "duplicates. Self-links are rejected; duplicate triples are idempotent."
    ),
    path="/api/links",
    methods=("POST",),
    requires_aggregator=True,
)
async def link_items(
    svc: AggregatorService,
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str | None, Body(DEFAULT_LINK_TYPE.value, embed=True)] = (
        DEFAULT_LINK_TYPE.value
    ),
) -> dict[str, Any]:
    """Record a typed link between two items across sources."""
    kind = _parse_link_type(link_type)
    await svc.link_items(
        from_item_id=from_item_id,
        to_item_id=to_item_id,
        link_type=kind,
    )
    return {
        "ok": True,
        "from_item_id": from_item_id,
        "to_item_id": to_item_id,
        "link_type": kind.value,
    }


@operation(
    name="unlink_items",
    description=(
        "Remove a previously-recorded link between two items. Returns "
        "{ok, removed} — removed=false means no matching link existed."
    ),
    path="/api/links/remove",
    methods=("POST",),
    requires_aggregator=True,
)
async def unlink_items(
    svc: AggregatorService,
    from_item_id: Annotated[str, Body(embed=True)],
    to_item_id: Annotated[str, Body(embed=True)],
    link_type: Annotated[str, Body(embed=True)],
) -> dict[str, Any]:
    """Remove a typed link between two items."""
    kind = _parse_link_type(link_type)
    removed = await svc.unlink_items(
        from_item_id=from_item_id,
        to_item_id=to_item_id,
        link_type=kind,
    )
    return {"ok": True, "removed": removed}


@operation(
    name="list_links",
    description=(
        "List all links touching this item. Returns {outgoing, incoming, truncated} "
        "where each entry carries {item_id, link_type, created_at, item_title, "
        "item_source}. Both direction lists are capped at 500 per call; "
        "`truncated` maps direction → bool when the cap hit."
    ),
    path="/api/items/{item_id}/links",
    methods=("GET",),
    requires_aggregator=True,
)
async def list_links(svc: AggregatorService, item_id: str) -> dict[str, Any]:
    """Return outgoing and incoming links touching ``item_id``."""
    payload = await svc.list_links(item_id)
    cap = 500
    outgoing = payload.get("outgoing", [])
    incoming = payload.get("incoming", [])
    return {
        "outgoing": outgoing[:cap],
        "incoming": incoming[:cap],
        "truncated": {
            "outgoing": len(outgoing) > cap,
            "incoming": len(incoming) > cap,
        },
    }
