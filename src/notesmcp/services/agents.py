"""Who is connected: active API keys with their recent activity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.security import api_keys as ak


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
            "expires_at": k.expires_at,
            "last_change": changes.get(k.prefix),
        }
        for k in await ak.list_keys(agg.cache)
        if k.revoked_at is None and not k.is_expired
    ]
    return {
        "keys": keys,
        "toolset": agg.settings.mcp_toolset,
        "changes_week": sum(week.get(str(k["prefix"]), 0) for k in keys),
        "pending_review": await agg.cache.count_unreviewed_changes(),
    }
