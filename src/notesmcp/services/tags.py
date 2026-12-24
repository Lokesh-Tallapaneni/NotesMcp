"""Tags as their list shows them: with item counts, most used first."""

from __future__ import annotations

from dataclasses import dataclass

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import Tag
from notesmcp.services.insights import tag_counts
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint


@dataclass(frozen=True, slots=True)
class TagWithCount:
    tag: Tag
    item_count: int


async def page_tags(
    agg: AggregatorService, *, q: str | None, limit: int, cursor: str | None
) -> Page[TagWithCount]:
    """Tags whose name contains ``q``, the busiest first, a page at a time; every tag is ranked
    before paging, so the first page holds the most used."""
    size = clip_limit(limit)
    words = (q or "").strip().lower()
    tags = [t for t in await agg.list_tags() if words in t.name.lower()]
    counts = await tag_counts(agg, include_archived=True)
    ranked = [TagWithCount(t, counts.get(str(t.id), 0)) for t in tags]
    ranked.sort(key=lambda t: t.item_count, reverse=True)
    return paged_window(ranked, cursor, size, query_fingerprint("tags", words))
