"""Who is connected: active API keys with their recent activity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.security import api_keys as ak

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


async def connected_keys(agg: AggregatorService) -> dict[str, Any]:
    """Active API keys with their scope, last use and last change (who is connected)."""
    changes = await agg.cache.last_change_by_actor()
    now = datetime.now(UTC)
    day = agg.local_day
    today = await agg.cache.changes_by_actor_since(day.start_of(day.today()))
    week = await agg.cache.changes_by_actor_since(now - timedelta(days=7))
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
        }
        for k in await ak.list_keys(agg.cache)
        if k.revoked_at is None and not k.is_expired
    ]
    return {
        "keys": keys,
        "live_now": sum(1 for k in keys if k["status"] == "active"),
        "toolset": agg.settings.mcp_toolset,
        "changes_week": sum(week.get(str(k["prefix"]), 0) for k in keys),
        "pending_review": await agg.cache.count_unreviewed_changes(),
    }
