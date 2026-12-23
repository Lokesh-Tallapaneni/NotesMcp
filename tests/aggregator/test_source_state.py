"""A source that missed its syncs reads stale everywhere (audit P1-8).

The health light was never amber for a configured source, so a source that had not synced for
days read ``ok`` on the Sources page, in ``/readyz``, in metrics and in the agent briefing.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, SyncResult, SyncState
from notesmcp.registry import lookup
from notesmcp.services.sources import health_report
from tests.databases import make_cache

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
# The default budget, read from the spec: Settings() here would run before the test fixtures.
BUDGET = lookup.get("todoist").sync.stale_secs


class _Source(BaseSource):
    name = "todoist"
    is_remote = True
    identity = ""

    def __init__(self, *, age_secs: float | None, error: str | None = None) -> None:
        self._age = age_secs
        self._error = error

    async def sync(self, *, since: datetime | None, identity: str | None) -> SyncResult:
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

    def sync_state(self) -> SyncState:
        last = None if self._age is None else NOW - timedelta(seconds=self._age)
        return SyncState(
            name=self.name, last_sync_at=last, ratelimit_remaining=None,
            ratelimit_resets_at=None, last_error=self._error, next_retry_after=None,
        )  # fmt: skip

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)


async def _state(tmp_path: Path, source: _Source) -> tuple[str, str]:
    cache = make_cache(str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    svc = AggregatorService(
        cache=cache,
        sources={source.name: source},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
        clock=lambda: NOW,
    )
    try:
        (card,) = await svc.list_sources()
        return card.state, (await health_report(svc)).status
    finally:
        await cache.close()


@pytest.mark.parametrize(
    ("source", "state", "ready"),
    [
        (_Source(age_secs=BUDGET + 40), "ok", "ready"),  # between timer ticks: still fine
        (_Source(age_secs=2 * BUDGET), "stale", "degraded"),  # a whole sync cycle missed
        (_Source(age_secs=3 * 86_400), "stale", "degraded"),
        (_Source(age_secs=None), "never_synced", "ready"),
        (_Source(age_secs=10, error="boom"), "failing", "degraded"),
    ],
)
async def test_the_source_state_and_readiness_follow_the_last_sync(
    tmp_path: Path, source: _Source, state: str, ready: str
) -> None:
    assert await _state(tmp_path, source) == (state, ready)
