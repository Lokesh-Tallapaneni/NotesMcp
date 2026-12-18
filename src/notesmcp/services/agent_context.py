"""The agent briefing: one de-duplicated read across today, inbox, assigned and stale work."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.source_card import SourceCard
from notesmcp.aggregator.views import STALE_DAYS
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item
from notesmcp.services.api_keys import KeyLimitsView, caller_limits
from notesmcp.services.pagination import CappedBuckets
from notesmcp.services.today import today_buckets

logger = logging.getLogger(__name__)

# Per-bucket caps keep the briefing payload bounded.
# Rows per bucket when no limit is given: small enough for an agent's tool-result budget on real
# data, with `counts` giving each bucket's full size.
AGENT_CONTEXT_PRIMARY_CAP = 10
AGENT_CONTEXT_INBOX_CAP = 10
AGENT_CONTEXT_STALE_CAP = 10
AGENT_CONTEXT_RECENTLY_DONE_CAP = 10


@dataclass(frozen=True, slots=True)
class AgentContextCounts:
    overdue: int
    due_today: int
    inbox: int
    assigned_to_me: int
    stale: int
    sources_healthy: int
    sources_amber: int
    sources_red: int
    sources_grey: int
    sources_unconfigured: int = 0


@dataclass(frozen=True, slots=True)
class AgentContext:
    """One-shot briefing across today's buckets, assigned, inbox and stale work, and source health.

    Today's buckets (``TODAY_BUCKETS``) page by cursor: ``truncated``, ``totals`` and
    ``next_cursor`` are keyed by bucket name.
    """

    generated_at: str
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    planned_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]
    inbox: tuple[Item, ...]
    assigned_to_me: tuple[Item, ...]
    stale: tuple[Item, ...]
    sources: tuple[SourceCard, ...]
    counts: AgentContextCounts
    truncated: dict[str, bool]
    totals: dict[str, int]
    next_cursor: dict[str, str | None]
    partial: bool = False
    # What this key is limited to; None when it reaches everything its scope allows.
    limits: KeyLimitsView | None = None


_NO_TODAY: CappedBuckets[Item] = CappedBuckets(shown={}, truncated={}, totals={}, next_cursor={})


async def agent_context(
    svc: AggregatorService,
    *,
    limit: int | None = None,
    bucket: str | None = None,
    cursor: str | None = None,
) -> AgentContext:
    """Compose a single LLM-friendly briefing across all sources.

    Dedup priority order: overdue > due_today > planned_today > assigned_to_me > inbox > stale;
    an item that fits several appears only in the first (snoozed_waking_today and recently_done
    are reference lists and may repeat one). ``limit`` caps every list (default: the per-bucket
    caps); ``counts`` are the full sizes before de-duplication and caps. With ``bucket`` (one of
    today's) only that bucket is answered, after ``cursor``, and the other lists are empty.
    A failed sub-read leaves its bucket empty and sets ``partial``.
    """
    # On-access freshness trigger — non-blocking. The briefing reflects
    # whatever is currently cached; freshly-scheduled syncs land on the
    # next call. Failures here must not crash the briefing.
    try:
        await svc.kick_stale_syncs()
    except Exception:
        logger.warning("agent_context_kick_failed", exc_info=True)

    def cap(default: int) -> int:
        return default if limit is None else limit

    primary = cap(AGENT_CONTEXT_PRIMARY_CAP)
    partial = False
    try:
        today = await today_buckets(svc, cap=primary, bucket=bucket, cursor=cursor)
    except ValidationError:
        raise  # a wrong bucket or cursor is the caller's to fix, not a partial briefing
    except Exception as exc:
        logger.warning(
            "agent_context_subcall_failed",
            extra={"sub_call": "today", "exc_class": type(exc).__name__},
        )
        today, partial = _NO_TODAY, True

    # Each bucket loads its own cap plus what the buckets before it can claim first, which is
    # all de-duplication can ever take from it; the full sizes are counted in SQL below.
    claimed = 3 * primary
    inbox_rows = cap(AGENT_CONTEXT_INBOX_CAP) + claimed
    stale_rows = cap(AGENT_CONTEXT_STALE_CAP) + claimed + cap(AGENT_CONTEXT_INBOX_CAP)
    paging = bucket is not None
    sub_labels = ("inbox", "assigned_to_me", "stale_open_tasks", "list_sources")
    raw = await asyncio.gather(
        _nothing() if paging else svc.inbox(limit=inbox_rows),
        _nothing() if paging else svc.find_assigned_to_me(source=None, limit=claimed),
        _nothing() if paging else svc.stale_open_tasks(min_age_days=STALE_DAYS, limit=stale_rows),
        svc.list_sources(),
        return_exceptions=True,
    )
    for label, result in zip(sub_labels, raw, strict=True):
        if isinstance(result, BaseException):
            partial = True
            logger.warning(
                "agent_context_subcall_failed",
                extra={"sub_call": label, "exc_class": type(result).__name__},
            )

    inbox_items: list[Item] = [] if isinstance(raw[0], BaseException) else raw[0]
    assigned_items: list[Item] = [] if isinstance(raw[1], BaseException) else raw[1]
    stale_items: list[Item] = [] if isinstance(raw[2], BaseException) else raw[2]
    source_cards: list[SourceCard] = [] if isinstance(raw[3], BaseException) else raw[3]
    limits = await caller_limits(svc)
    if limits is not None and limits["projects"]:
        source_cards = []  # sources are server-wide, which a key fenced to projects cannot see

    def shown(name: str) -> tuple[Item, ...]:
        return tuple(today.shown.get(name, ()))

    # Today's action buckets never overlap; what they show is claimed before the rest.
    seen: set[ItemId] = {
        item.id for name in ("overdue", "due_today", "planned_today") for item in shown(name)
    }

    def take(items: Iterable[Item], cap: int) -> tuple[Item, ...]:
        picked: list[Item] = []
        for it in items:
            if it.id in seen:
                continue
            seen.add(it.id)
            picked.append(it)
            if len(picked) >= cap:
                break
        return tuple(picked)

    assigned_to_me = take(sorted(assigned_items, key=lambda i: i.updated_at, reverse=True), primary)
    # inbox and stale: preserve the order returned by the underlying call.
    inbox_dedup = take(inbox_items, cap(AGENT_CONTEXT_INBOX_CAP))
    stale = take(stale_items, cap(AGENT_CONTEXT_STALE_CAP))
    try:
        totals = await svc.briefing_totals()
    except Exception:
        logger.warning("agent_context_counts_failed", exc_info=True)
        partial = True
        totals = {
            "overdue": len(shown("overdue")),
            "due_today": len(shown("due_today")),
            "inbox": len(inbox_dedup),
            "assigned_to_me": len(assigned_to_me),
            "stale": len(stale),
        }

    counts = AgentContextCounts(
        overdue=totals["overdue"],
        due_today=totals["due_today"],
        inbox=totals["inbox"],
        assigned_to_me=totals["assigned_to_me"],
        stale=totals["stale"],
        sources_healthy=sum(1 for c in source_cards if c.health == "green"),
        sources_amber=sum(1 for c in source_cards if c.health == "amber"),
        sources_red=sum(1 for c in source_cards if c.health == "red"),
        sources_grey=sum(1 for c in source_cards if c.health == "grey"),
        sources_unconfigured=sum(1 for c in source_cards if c.unconfigured),
    )

    return AgentContext(
        generated_at=svc.clock().isoformat(),
        overdue=shown("overdue"),
        due_today=shown("due_today"),
        planned_today=shown("planned_today"),
        snoozed_waking_today=shown("snoozed_waking_today"),
        recently_done=shown("recently_done"),
        inbox=inbox_dedup,
        assigned_to_me=assigned_to_me,
        stale=stale,
        sources=tuple(source_cards),
        counts=counts,
        truncated=today.truncated,
        totals=today.totals,
        next_cursor=today.next_cursor,
        partial=partial,
        limits=limits,
    )


async def _nothing() -> list[Item]:
    """A sub-read skipped while one of today's buckets is paged."""
    return []


__all__ = [
    "AGENT_CONTEXT_INBOX_CAP",
    "AGENT_CONTEXT_PRIMARY_CAP",
    "AGENT_CONTEXT_RECENTLY_DONE_CAP",
    "AGENT_CONTEXT_STALE_CAP",
    "AgentContext",
    "AgentContextCounts",
    "agent_context",
]
