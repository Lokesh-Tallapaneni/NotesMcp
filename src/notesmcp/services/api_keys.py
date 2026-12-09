"""API-key and credential-check operations for the Settings screens."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.trial import trial_health_check
from notesmcp.providers.contract import HealthCheck
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import KINDS, require_person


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
    if not label.strip():
        raise ValidationError(field="label", reason="label is required")
    if kind not in KINDS:
        raise ValidationError(field="kind", reason="must be agent or person")
    return await ak.mint(agg.cache, label=label, scope=scope, expires_at=expires_at, kind=kind)


async def revoke(agg: AggregatorService, *, prefix: str) -> bool:
    """Revoke a key by prefix; False when no such key exists.

    An agent key may revoke agent keys only: a person's key (the phone's, say) is the owner's.
    """
    target = next((k for k in await ak.list_keys(agg.cache) if k.prefix == prefix), None)
    if target is not None and target.kind == "person":
        require_person("revoke a person's key")
    return await ak.revoke(agg.cache, prefix=prefix)


async def trial_check(
    agg: AggregatorService, source: str, values: dict[str, str | None]
) -> HealthCheck:
    """Run a source's health check with unsaved credentials."""
    return await trial_health_check(source, values, cache=agg.cache, settings=agg.settings)


def expiry_after(days: int | None) -> datetime | None:
    """When a key minted now with a lifetime of ``days`` expires (None: never)."""
    if days is None:
        return None
    if days < 1:
        raise ValidationError(field="expires_days", reason="must be at least 1")
    return datetime.now(UTC) + timedelta(days=days)
