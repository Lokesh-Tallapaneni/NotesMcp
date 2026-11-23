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

from notesmcp.aggregator.provider import RemoteHit, RemoteSearchableSource, SourceProvider
from notesmcp.aggregator.sync import below_ratelimit_floor
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import Clock, utc_now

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
        hits = await asyncio.wait_for(source.search_remote(text, limit), timeout=timeout_secs)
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
        if not isinstance(source, RemoteSearchableSource):
            continue
        status = await source.sync_status()
        floor = int(getattr(settings, f"{name}_ratelimit_floor", 0) or 0)
        if below_ratelimit_floor(status, floor, now=clock()):
            result.sources[name] = "skipped_ratelimit"
            continue
        jobs.append(_search_one(name, source, text, limit, timeout_secs))
    for name, state, hits in await asyncio.gather(*jobs):
        result.sources[name] = state
        for hit in hits:
            existing = await cache.get_item_by_external(source=name, external_id=hit.external_id)
            if existing is None or existing.get("is_placeholder"):
                result.hits.append(hit)
    return result
