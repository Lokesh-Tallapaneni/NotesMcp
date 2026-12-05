"""The write gate: every item mutation passes scope, agent rules, lock, change log and event."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import HeldByRuleError
from notesmcp.credentials.store import CredentialStore
from notesmcp.security.scope import Actor, acting_as

AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


@pytest.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = UnifiedCache(path=str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def agg(cache: UnifiedCache) -> AggregatorService:
    return AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


async def _synced(cache: UnifiedCache, item_id: str = "gh-1", source: str = "github") -> str:
    await cache.upsert_item(
        id=item_id,
        source=source,
        external_id=f"{source}#1",
        title="Synced issue",
        body="",
        is_task=True,
        done=False,
    )
    return item_id


# ---------------------------------------------------------------- the gate itself


async def test_a_local_only_write_takes_the_local_lock_and_runs_in_a_transaction(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)
    seen: dict[str, Any] = {}

    async def apply(row: dict[str, Any]) -> str:
        seen["in_transaction"] = cache._current_transaction() is not None
        seen["local_locked"] = agg._locks["local"].locked()
        seen["github_locked"] = agg._locks["github"].locked()
        return str(row["id"])

    assert await agg._writes._gated(item, "set_priority", apply, local_only=True) == item
    assert seen == {"in_transaction": True, "local_locked": True, "github_locked": False}


async def test_a_write_that_reaches_the_remote_takes_its_source_lock_outside_a_transaction(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)
    seen: dict[str, Any] = {}

    async def apply(_row: dict[str, Any]) -> None:
        seen["in_transaction"] = cache._current_transaction() is not None
        seen["github_locked"] = agg._locks["github"].locked()

    await agg._writes._gated(item, "set_body", apply, local_only=False)
    assert seen == {"in_transaction": False, "github_locked": True}


async def test_the_hold_rule_applies_only_to_writes_that_reach_the_remote(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)

    async def apply(_row: dict[str, Any]) -> bool:
        return True

    with acting_as(AGENT):
        assert await agg._writes._gated(item, "set_priority", apply, local_only=True)
        with pytest.raises(HeldByRuleError):
            await agg._writes._gated(item, "set_body", apply, local_only=False)


async def test_a_failing_local_only_write_rolls_back(
    agg: AggregatorService, cache: UnifiedCache
) -> None:
    item = await _synced(cache)

    async def apply(_row: dict[str, Any]) -> None:
        await cache.set_priority(item, "high")
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await agg._writes._gated(item, "set_priority", apply, local_only=True)
    assert await cache.get_priorities([item]) == {}
