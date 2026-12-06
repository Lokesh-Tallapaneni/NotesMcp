"""API-key and credential-check operations for the Settings screens."""

from __future__ import annotations

from datetime import datetime

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.provider import HealthCheck
from notesmcp.credentials.trial import trial_health_check
from notesmcp.security import api_keys as ak


async def list_keys(agg: AggregatorService) -> list[ak.APIKey]:
    """Every API key, newest first."""
    return await ak.list_keys(agg.cache)


async def mint(
    agg: AggregatorService,
    *,
    label: str,
    scope: str,
    expires_at: datetime | None,
    kind: str = "agent",
) -> ak.MintedKey:
    """Create a key; the returned object carries the one-time token."""
    return await ak.mint(agg.cache, label=label, scope=scope, expires_at=expires_at, kind=kind)


async def revoke(agg: AggregatorService, *, prefix: str) -> bool:
    """Revoke a key by prefix; False when no such key exists."""
    return await ak.revoke(agg.cache, prefix=prefix)


async def trial_check(
    agg: AggregatorService, source: str, values: dict[str, str | None]
) -> HealthCheck:
    """Run a source's health check with unsaved credentials."""
    return await trial_health_check(source, values, cache=agg.cache, settings=agg.settings)
