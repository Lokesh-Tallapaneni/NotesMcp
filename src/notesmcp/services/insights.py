"""Tag counts for the tags page. The Insights figures are ``AggregatorService.stats`` (one
definition, counted like the lists), so there is no second dashboard tally here."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService

__all__ = ["tag_counts"]


async def tag_counts(
    svc: AggregatorService, *, source: str | None = None, include_archived: bool = True
) -> dict[str, int]:
    """``{tag_id: number of items}``."""
    return await svc.cache.count_items_per_tag(source=source, include_archived=include_archived)
