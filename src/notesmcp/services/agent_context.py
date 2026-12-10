"""The agent briefing: one de-duplicated read across today, inbox, assigned and stale work."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.source_card import SourceCard
from notesmcp.aggregator.views import STALE_DAYS
from notesmcp.cache.unified import NO_LIMIT
from notesmcp.core.ids import ItemId
from notesmcp.core.models import Item
from notesmcp.core.views import TodayBuckets
from notesmcp.services.api_keys import KeyLimitsView, caller_limits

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
    """One-shot briefing across overdue / due-today / assigned / inbox / stale + source health."""

    generated_at: str
    overdue: tuple[Item, ...]
    due_today: tuple[Item, ...]
    snoozed_waking_today: tuple[Item, ...]
    recently_done: tuple[Item, ...]
    inbox: tuple[Item, ...]
    assigned_to_me: tuple[Item, ...]
    stale: tuple[Item, ...]
    sources: tuple[SourceCard, ...]
    counts: AgentContextCounts
    partial: bool = False
    # What this key is limited to; None when it reaches everything its scope allows.
    limits: KeyLimitsView | None = None


async def agent_context(svc: AggregatorService, *, limit: int | None = None) -> AgentContext:
    """Compose a single LLM-friendly briefing across all sources.

    Dedup priority order: overdue > due_today > assigned_to_me > inbox > stale.
    An item that satisfies multiple buckets appears only in the highest-priority one.
    Returns partial=True if any sub-query failed; the affected bucket is empty. ``limit``
    caps every list bucket (default: the per-bucket caps); ``counts`` are always the full
    bucket sizes before de-duplication and caps.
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

    # Each bucket loads its own cap plus what the buckets before it can claim first, which is
    # all de-duplication can ever take from it; the full sizes are counted in SQL below.
    primary = cap(AGENT_CONTEXT_PRIMARY_CAP)
    inbox_rows = cap(AGENT_CONTEXT_INBOX_CAP) + 3 * primary
    stale_rows = cap(AGENT_CONTEXT_STALE_CAP) + 3 * primary + cap(AGENT_CONTEXT_INBOX_CAP)
    sub_labels = ("today", "inbox", "assigned_to_me", "stale_open_tasks", "list_sources")
    raw = await asyncio.gather(
        svc.today(
            limit=primary,
            snoozed_limit=NO_LIMIT if limit is None else limit,
            done_limit=cap(AGENT_CONTEXT_RECENTLY_DONE_CAP),
        ),
        svc.inbox(limit=inbox_rows),
        svc.find_assigned_to_me(source=None, limit=3 * primary),
        svc.stale_open_tasks(min_age_days=STALE_DAYS, limit=stale_rows),
        svc.list_sources(),
        return_exceptions=True,
    )
    partial = False
    for label, result in zip(sub_labels, raw, strict=True):
        if isinstance(result, BaseException):
            partial = True
            logger.warning(
                "agent_context_subcall_failed",
                extra={"sub_call": label, "exc_class": type(result).__name__},
            )

    today_buckets = (
        raw[0]
        if not isinstance(raw[0], BaseException)
        else TodayBuckets(overdue=(), due_today=(), snoozed_waking_today=(), recently_done=())
    )
    inbox_items: list[Item] = [] if isinstance(raw[1], BaseException) else raw[1]
    assigned_items: list[Item] = [] if isinstance(raw[2], BaseException) else raw[2]
    stale_items: list[Item] = [] if isinstance(raw[3], BaseException) else raw[3]
    source_cards: list[SourceCard] = [] if isinstance(raw[4], BaseException) else raw[4]
    limits = await caller_limits(svc)
    if limits is not None and limits["projects"]:
        source_cards = []  # sources are server-wide, which a key fenced to projects cannot see

    seen: set[ItemId] = set()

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

    # Cap by oldest-due-first for time-sensitive buckets so the most-overdue
    # / earliest-due items survive cap pressure rather than being dropped.
    far_future = datetime.max.replace(tzinfo=UTC)

    def by_due_asc(items: Iterable[Item]) -> list[Item]:
        return sorted(items, key=lambda i: i.due_at if i.due_at is not None else far_future)

    def newest_first(items: Iterable[Item]) -> list[Item]:
        return sorted(items, key=lambda i: i.updated_at, reverse=True)

    overdue = take(by_due_asc(today_buckets.overdue), cap(AGENT_CONTEXT_PRIMARY_CAP))
    due_today = take(by_due_asc(today_buckets.due_today), cap(AGENT_CONTEXT_PRIMARY_CAP))
    assigned_to_me = take(newest_first(assigned_items), cap(AGENT_CONTEXT_PRIMARY_CAP))
    # inbox and stale: preserve the order returned by the underlying call.
    inbox_dedup = take(inbox_items, cap(AGENT_CONTEXT_INBOX_CAP))
    stale = take(stale_items, cap(AGENT_CONTEXT_STALE_CAP))

    # Reference lists — overlap with the above by design.
    recently_done = tuple(
        newest_first(today_buckets.recently_done)[: cap(AGENT_CONTEXT_RECENTLY_DONE_CAP)]
    )
    snoozed_waking_today = tuple(today_buckets.snoozed_waking_today)
    try:
        totals = await svc.briefing_totals()
    except Exception:
        logger.warning("agent_context_counts_failed", exc_info=True)
        partial = True
        totals = {
            "overdue": len(overdue),
            "due_today": len(due_today),
            "inbox": len(inbox_dedup),
            "assigned_to_me": len(assigned_to_me),
            "stale": len(stale),
        }

    sources_healthy = sum(1 for c in source_cards if c.health == "green")
    sources_unconfigured = sum(1 for c in source_cards if c.unconfigured)
    sources_amber = sum(1 for c in source_cards if c.health == "amber")
    sources_red = sum(1 for c in source_cards if c.health == "red")
    sources_grey = sum(1 for c in source_cards if c.health == "grey")

    counts = AgentContextCounts(
        overdue=totals["overdue"],
        due_today=totals["due_today"],
        inbox=totals["inbox"],
        assigned_to_me=totals["assigned_to_me"],
        stale=totals["stale"],
        sources_healthy=sources_healthy,
        sources_amber=sources_amber,
        sources_red=sources_red,
        sources_grey=sources_grey,
        sources_unconfigured=sources_unconfigured,
    )

    return AgentContext(
        generated_at=svc.clock().isoformat(),
        overdue=overdue,
        due_today=due_today,
        snoozed_waking_today=snoozed_waking_today,
        recently_done=recently_done,
        inbox=inbox_dedup,
        assigned_to_me=assigned_to_me,
        stale=stale,
        sources=tuple(source_cards),
        counts=counts,
        partial=partial,
        limits=limits,
    )


__all__ = [
    "AGENT_CONTEXT_INBOX_CAP",
    "AGENT_CONTEXT_PRIMARY_CAP",
    "AGENT_CONTEXT_RECENTLY_DONE_CAP",
    "AGENT_CONTEXT_STALE_CAP",
    "AgentContext",
    "AgentContextCounts",
    "agent_context",
]
