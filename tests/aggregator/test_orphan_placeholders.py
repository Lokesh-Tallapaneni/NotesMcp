"""Placeholders nothing references are removed after a complete sync, and only then."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.aggregator.events import EventBus
from notesmcp.aggregator.hook_runner import HookRunner
from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.people import PeopleCollaborator
from notesmcp.aggregator.sync import SyncCollaborator
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.hooks.contract import HookContext, HookSpec
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import SyncResult, SyncState
from tests.databases import make_cache


class _Source(BaseSource):
    is_remote = True
    name = "github"
    identity = ""

    def __init__(self, outcome: str) -> None:
        self._outcome = outcome

    def sync_state(self) -> SyncState:
        return SyncState(
            name="github",
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def sync(self, *, since: Any, identity: Any) -> SyncResult:
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=1, outcome=self._outcome)  # type: ignore[arg-type]


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _sync(cache: UnifiedCache, outcome: str) -> None:
    collab = SyncCollaborator(
        cache=cache,
        sources={"github": _Source(outcome)},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=None,  # type: ignore[arg-type]
        clock=lambda: datetime.now(UTC),
        locks=LockRegistry(),
        events=EventBus(),
        hooks=HookRunner((), context=_no_hook_context, coalesce=nullcontext),
        people=PeopleCollaborator(cache=None, sources={}),  # type: ignore[arg-type]
    )
    await collab.sync_source("github")


async def _placeholders(cache: UnifiedCache) -> set[str]:
    async with (
        cache.connect() as conn,
        conn.execute("SELECT external_id FROM items WHERE is_placeholder = 1") as cur,
    ):
        return {str(r[0]) for r in await cur.fetchall()}


@pytest.mark.parametrize(("outcome", "left"), [("ok", {"o/r#2"}), ("partial", {"o/r#1", "o/r#2"})])
async def test_only_a_complete_sync_removes_unreferenced_placeholders(
    cache: UnifiedCache, outcome: str, left: set[str]
) -> None:
    await cache.upsert_item(
        id="01J0000000000000000000REAL", source="github", external_id="o/r#5", title="real"
    )
    for n in (1, 2):
        await cache.ensure_placeholder(
            id=f"01J00000000000000000GHOST{n}",
            source="github",
            external_id=f"o/r#{n}",
            title=f"o/r#{n}",
            external_url=None,
        )
    await cache.set_item_parent(
        item_id="01J0000000000000000000REAL", parent_id="01J00000000000000000GHOST2"
    )
    await _sync(cache, outcome)
    assert await _placeholders(cache) == left


def _no_hook_context(spec: HookSpec) -> HookContext:
    raise AssertionError(f"no hook should run here: {spec.name}")
