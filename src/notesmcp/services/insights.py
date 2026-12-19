"""Tag counts for the tags page. The Insights figures are ``AggregatorService.stats`` (one
definition, counted like the lists), so there is no second dashboard tally here."""

from __future__ import annotations

from collections.abc import Sequence

from notesmcp.aggregator import AggregatorService

__all__ = ["tag_counts"]


async def tag_counts(
    svc: AggregatorService,
    *,
    source: str | None = None,
    include_archived: bool = True,
    tag_ids: Sequence[str] | None = None,
) -> dict[str, int]:
    """``{tag_id: number of items}``, for every tag or only ``tag_ids``."""
    return await svc.cache.count_items_per_tag(
        source=source, include_archived=include_archived, tag_ids=tag_ids
    )
