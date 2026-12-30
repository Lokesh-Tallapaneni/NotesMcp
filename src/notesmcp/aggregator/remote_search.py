"""Live provider search for items that were never synced (P31).

Runs each searchable source's own search API in parallel under a time limit, skips sources close
to their rate limit, and drops hits that are already cached. Results are labelled "not synced";
``import_remote`` stores one as a normal item.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from notesmcp.aggregator.sync import below_ratelimit_floor
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import Clock, utc_now
from notesmcp.providers.contract import (
    RemoteHit,
    RemoteSearchableSource,
    SourceProvider,
    searchable,
)

logger = logging.getLogger(__name__)

__all__ = ["RemoteSearchResult", "remote_search"]


@dataclass(slots=True)
class RemoteSearchResult:
    hits: list[RemoteHit] = field(default_factory=list)
    # Per source: ok | timeout | skipped_ratelimit | error
    sources: dict[str, str] = field(default_factory=dict)


async def _search_one(
    name: str, source: RemoteSearchableSource, text: str, limit: int, timeout_secs: float
) -> tuple[str, str, list[RemoteHit]]:
    try:
        async with asyncio.timeout(timeout_secs):
            hits = await source.search_remote(text, limit)
    except TimeoutError:
        return name, "timeout", []
    except Exception:
        logger.exception("remote_search_failed", extra={"source": name})
        return name, "error", []
    return name, "ok", hits


async def remote_search(
    sources: Mapping[str, SourceProvider],
    cache: UnifiedCache,
    settings: Settings,
    text: str,
    *,
    limit: int,
    timeout_secs: float,
    only: Iterable[str] | None = None,
    clock: Clock = utc_now,
) -> RemoteSearchResult:
    """Search every capable source at once; slow, failing or rate-limited ones are reported."""
    result = RemoteSearchResult()
    wanted = set(only) if only is not None else None
    jobs = []
    for name, source in sources.items():
        if wanted is not None and name not in wanted:
            continue
        if not searchable(source, name):
            continue
        status = sources[name].sync_state()
        floor = settings.ratelimit_floor(name)
        if below_ratelimit_floor(status, floor, now=clock()):
            result.sources[name] = "skipped_ratelimit"
            continue
        jobs.append(_search_one(name, source, text, limit, timeout_secs))
    for name, state, hits in await asyncio.gather(*jobs):
        result.sources[name] = state
        known = await cache.get_items_by_external_ids(
            source=name, external_ids=[hit.external_id for hit in hits]
        )
        for hit in hits:
            existing = known.get(hit.external_id)
            if existing is None or existing.get("is_placeholder"):
                result.hits.append(hit)
    return result
