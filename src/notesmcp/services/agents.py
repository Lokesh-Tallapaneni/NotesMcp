"""Who is connected: active API keys with their recent activity."""

from __future__ import annotations

import logging
import math
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.agents import messaging
from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotesMCPError
from notesmcp.security import api_keys as ak
from notesmcp.services import api_keys as key_service
from notesmcp.services.pagination import PageFields, clip_limit, paged_window, query_fingerprint

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

ACTIVE_WINDOW = timedelta(minutes=5)


def key_status(last_used_at: str | datetime | None, now: datetime) -> str:
    """``active``: used in the last five minutes; ``idle``: used before that; ``never``: unused."""
    if not last_used_at:
        return "never"
    used = datetime.fromisoformat(last_used_at) if isinstance(last_used_at, str) else last_used_at
    if used.tzinfo is None:
        used = used.replace(tzinfo=UTC)
    return "active" if now - used < ACTIVE_WINDOW else "idle"


def _last_change(row: dict[str, Any] | None) -> dict[str, str] | None:
    """What the connected-keys panel shows of a key's latest change: the operation and when."""
    return None if row is None else {"op": str(row["op"]), "at": str(row["at"])}


class ConnectedKeys(PageFields):
    items: list[dict[str, Any]]
    total: int | None
    live_now: int
    toolset: str
    changes_week: int
    pending_review: int


async def connected_keys(
    agg: AggregatorService, limit: int = 100, cursor: str | None = None
) -> ConnectedKeys:
    """Active API keys with their scope, last use and last change; the sums cover every key."""
    changes = await agg.cache.get_last_change_by_actor()
    live = [k for k in await ak.list_keys(agg.cache) if k.revoked_at is None and not k.is_expired]
    limits = await key_service.describe_limits(agg, live)
    day = agg.local_day
    now = day.now()
    today = await agg.cache.list_changes_by_actor_since(day.start_of(day.today()))
    week = await agg.cache.list_changes_by_actor_since(now - timedelta(days=7))
    keys = [
        {
            "changes_today": today.get(k.prefix, 0),
            "changes_week": week.get(k.prefix, 0),
            "label": k.label,
            "prefix": k.prefix,
            "scope": k.scope,
            "kind": k.kind,
            "last_used_at": k.last_used_at,
            "status": key_status(k.last_used_at, now),
            "expires_at": k.expires_at,
            "last_change": _last_change(changes.get(k.prefix)),
            "reach": limits[k.prefix]["reach"],
        }
        for k in live
    ]
    page = paged_window(keys, cursor, clip_limit(limit), query_fingerprint("connected_keys"))
    return {
        "items": page.window,
        "next_cursor": page.next_cursor,
        "limit": page.limit,
        "total": page.total,
        "live_now": sum(1 for k in keys if k["status"] == "active"),
        "toolset": agg.settings.mcp_toolset,
        "changes_week": sum(week.get(str(k["prefix"]), 0) for k in keys),
        "pending_review": await agg.cache.count_unreviewed_changes(),
    }


@dataclass(frozen=True, slots=True)
class Broadcast:
    """Who a broadcast reached now, whose copy waits for the owner, and why any were skipped."""

    sent_to: list[str]
    held: list[str]
    skipped: dict[str, str]


async def broadcast(
    cache: UnifiedCache,
    wake: WakeRegistry,
    *,
    from_prefix: str,
    body: str,
    publish_event: messaging.EventPublisher | None,
) -> Broadcast:
    """Send ``body`` to every other live agent; one peer's failure never stops the rest."""
    sent: list[str] = []
    held: list[str] = []
    skipped: dict[str, str] = {}
    for peer in await messaging.list_agents(cache):
        if peer.prefix == from_prefix:
            continue
        try:
            post = await messaging.send_post(
                cache,
                wake,
                from_prefix=from_prefix,
                to_prefixes=[peer.prefix],
                body=body,
                publish_event=publish_event,
            )
        except NotesMCPError as exc:
            # A full queue, or a key revoked since the list was read: report it, keep going.
            logger.info(
                "agent_broadcast_skipped",
                extra={"from_prefix": from_prefix, "to_prefix": peer.prefix, "code": exc.code},
            )
            skipped[peer.prefix] = str(exc)
        else:
            (held if post.held is not None else sent).append(peer.prefix)
    return Broadcast(sent_to=sent, held=held, skipped=skipped)


TURN_OUTCOMES = ("done", "failed", "timed_out")
_METRICS_WINDOW = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class AgentMetrics:
    """Agent messaging at one moment, for ``/metrics``."""

    unread: dict[str, int]
    held: int
    turns: dict[str, int]
    # Turn seconds over the last hour by quantile (nearest rank); empty with no ended turn.
    turn_seconds: dict[str, float]


class SendRefusals:
    """Agent sends and broadcasts refused since the server started, by error code."""

    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()

    def record(self, code: str) -> None:
        self.counts[code] += 1


async def agent_metrics(cache: UnifiedCache, *, now: datetime) -> AgentMetrics:
    """Inbox depth per agent, held messages, and the last hour's turn outcomes and times."""
    ended = await cache.agents.list_agent_turns_ended_since((now - _METRICS_WINDOW).isoformat())
    turns = dict.fromkeys(TURN_OUTCOMES, 0)
    seconds: list[float] = []
    for turn in ended:
        turns[turn.outcome] = turns.get(turn.outcome, 0) + 1
        if turn.ended_at is not None:
            started = datetime.fromisoformat(turn.started_at)
            seconds.append((datetime.fromisoformat(turn.ended_at) - started).total_seconds())
    seconds.sort()
    quantiles = (
        {q: seconds[max(0, math.ceil(float(q) * len(seconds)) - 1)] for q in ("0.5", "0.95")}
        if seconds
        else {}
    )
    return AgentMetrics(
        unread=await cache.agents.count_unread_agent_messages(),
        held=await cache.agents.count_held(),
        turns=turns,
        turn_seconds=quantiles,
    )
