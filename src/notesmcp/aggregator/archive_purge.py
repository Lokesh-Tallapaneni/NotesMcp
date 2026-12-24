"""Permanent removal of archived items: on request, for the whole archive, and past retention."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from notesmcp.security.scope import (
    current_actor,
    current_request_id,
    is_agent,
    require_scope,
)

if TYPE_CHECKING:
    from notesmcp.aggregator.service import AggregatorService

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PurgeResult:
    """What a purge removed and what it refused to."""

    deleted: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)


async def purge_items(agg: AggregatorService, item_ids: list[str]) -> PurgeResult:
    """Delete these archived local items for good (admin only); others are skipped with a reason."""
    require_scope("admin")
    return await _purge(agg, item_ids, actor_label=None)


async def empty_archive(agg: AggregatorService) -> PurgeResult:
    """Delete every archived local item (admin only)."""
    require_scope("admin")
    return await _purge(agg, await agg.cache.list_archived_local_ids(), actor_label=None)


async def purge_expired(agg: AggregatorService, *, now: datetime | None = None) -> int:
    """Delete archived local items past the retention window; returns how many (0 = disabled)."""
    days = agg.settings.archive_retention_days
    if days <= 0:
        return 0
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    ids = await agg.cache.list_archived_local_ids(archived_before=cutoff)
    if not ids:
        return 0
    result = await _purge(agg, ids, actor_label="retention")
    logger.info("archive_purged", extra={"count": len(result.deleted), "retention_days": days})
    return len(result.deleted)


async def _purge(
    agg: AggregatorService, item_ids: list[str], *, actor_label: str | None
) -> PurgeResult:
    actor = current_actor()
    # The deletions, their dismissed review rows and one history row per item (all written at
    # once) land together: a purge never removes items without leaving their history.
    async with agg.cache.transaction():
        deleted, skipped, files = await agg.cache.delete_archived_items(item_ids)
        await agg.cache.dismiss_changes_for_items(deleted)
        await agg.cache.record_changes(
            actor_prefix=actor.prefix if actor else "system",
            actor_label=actor_label or (actor.label if actor else "system"),
            request_id=current_request_id(),
            by_agent=is_agent(actor),
            changes=[(item_id, "purge_item", None) for item_id in deleted],
        )
    # Announced once for the whole purge, after it is committed.
    if deleted:
        await agg.publish_event({"type": "item_changed", "op": "bulk", "count": len(deleted)})
    base = agg.settings.attachments_path
    if base is not None:
        for name in files:
            # The rows are gone; a file that cannot be removed now is logged, not fatal.
            try:
                await asyncio.to_thread((base / name).unlink, missing_ok=True)
            except OSError:
                logger.exception("attachment_unlink_failed", extra={"stored_name": name})
    return PurgeResult(deleted=deleted, skipped=skipped)
