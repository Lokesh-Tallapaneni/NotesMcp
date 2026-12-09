"""Who last changed an item, and the workspace activity feed."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.views import ActivityEvent
from notesmcp.security.scope import Actor, is_agent
from notesmcp.services.pagination import (
    Page,
    clip_limit,
    item_cursor,
    query_fingerprint,
    read_item_cursor,
)


async def activity_page(
    svc: AggregatorService, limit: int, cursor: str | None
) -> Page[ActivityEvent]:
    """One page of the activity feed, newest first.

    The cursor is a keyset ``(when, item id)``, not an offset, so newer activity meanwhile pushes
    no event onto the next page twice.
    """
    limit = clip_limit(limit)
    query = query_fingerprint("list_activity")
    position = read_item_cursor(cursor, query)
    before = None
    if position is not None:
        try:
            before = (datetime.fromisoformat(position[0]), position[1])
        except ValueError as exc:
            raise ValidationError(field="cursor", reason="not a valid cursor") from exc
    events = await svc.recent_activity(limit=limit + 1, before=before)
    window, last = events[:limit], (events[limit - 1] if len(events) > limit else None)
    return Page(
        window=window,
        next_cursor=None
        if last is None
        else item_cursor(last.occurred_at.isoformat(), str(last.item_id), query),
        limit=limit,
    )


async def latest_changes(svc: AggregatorService, item_ids: list[str]) -> dict[str, dict[str, Any]]:
    """The newest logged change per item id."""
    if not item_ids:
        return {}
    return await svc.cache.get_latest_changes_by_ids(item_ids)


async def record_refused_write(
    agg: AggregatorService,
    *,
    item_id: str,
    op: str,
    needed: str,
    actor: Actor,
    request_id: str | None,
) -> None:
    """Log that a key was refused a write to an item; an id that does not exist is not logged."""
    await agg.cache.record_refusal(
        item_id=item_id,
        op=op,
        needed=needed,
        actor_prefix=actor.prefix,
        actor_label=actor.label,
        by_agent=is_agent(actor),
        request_id=request_id,
    )
