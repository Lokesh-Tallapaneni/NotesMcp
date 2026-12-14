"""Projects' people are fetched after a good sync and kept when a fetch fails."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from notesmcp.aggregator.people import REFRESH_EVERY, REFRESH_JOB
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import AdapterError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, ProjectPerson, SyncResult, SyncState
from tests.databases import make_cache


class _PeopleSource(BaseSource):
    """A github-named source whose people and sync outcome the test sets."""

    is_remote = True
    identity = ""

    def __init__(self) -> None:
        self.name = "github"
        self.people: dict[str, list[ProjectPerson]] = {}
        self.fail_people = False
        self.outcome = "ok"
        self.asked = 0

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome=self.outcome)

    def sync_state(self) -> SyncState:
        return SyncState(
            name=self.name,
            last_sync_at=None,
            ratelimit_remaining=None,
            ratelimit_resets_at=None,
            last_error=None,
            next_retry_after=None,
        )

    async def backend_info(self) -> dict[str, object]:
        return {"backend": self.name, "identity": {}, "is_remote": True}

    async def health_check(self) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)

    async def set_assignee(self, *, external_id, external_url, assignee) -> None:  # type: ignore[no-untyped-def]
        return None

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        self.asked += 1
        if self.fail_people:
            raise AdapterError(backend="github", message="people refused")
        return self.people.get(project_external_id, [])


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def source() -> _PeopleSource:
    return _PeopleSource()


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
async def svc(cache: UnifiedCache, source: _PeopleSource, clock: _Clock) -> AggregatorService:
    await cache.upsert_project(id="pg", source="github", external_id="o/r", name="o/r")
    await cache.upsert_project(id="pl", source="local", external_id=None, name="Home")
    return AggregatorService(
        cache=cache,
        sources={"github": source},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
        clock=clock,
    )


def _octo() -> ProjectPerson:
    return ProjectPerson(person_id="octo", display_name="octo")


async def test_ok_sync_stores_project_people(
    svc: AggregatorService, source: _PeopleSource, cache: UnifiedCache
) -> None:
    source.people["o/r"] = [_octo()]
    await svc.sync_source("github")
    assert [p.person_id for p in await cache.list_project_people("pg")] == ["octo"]


async def test_failed_people_fetch_keeps_last_list_and_counts_failure(
    svc: AggregatorService, source: _PeopleSource, cache: UnifiedCache, clock: _Clock
) -> None:
    source.people["o/r"] = [_octo()]
    await svc.sync_source("github")
    source.fail_people = True
    clock.now += REFRESH_EVERY
    await svc.sync_source("github")
    assert [p.person_id for p in await cache.list_project_people("pg")] == ["octo"]
    assert svc.extension_failures()["jobs"][REFRESH_JOB] == 1


async def test_failed_sync_does_not_refresh_people(
    svc: AggregatorService, source: _PeopleSource, cache: UnifiedCache
) -> None:
    source.people["o/r"] = [_octo()]
    source.outcome = "failed"
    await svc.sync_source("github")
    assert await cache.list_project_people("pg") == []


async def test_refresh_leaves_assignees_untouched(
    svc: AggregatorService, source: _PeopleSource, cache: UnifiedCache
) -> None:
    item = await cache.upsert_item(
        id="i1", source="github", external_id="o/r#1", title="Bug", project_id="pg"
    )
    await cache.set_assignee(item, "gone-user")
    source.people["o/r"] = [_octo()]
    await svc.sync_source("github")
    assert (await cache.get_assignees([item]))[item] == "gone-user"


async def test_people_for_local_item_uses_local_rows(
    svc: AggregatorService, cache: UnifiedCache
) -> None:
    item = await cache.upsert_item(
        id="i2", source="local", external_id="i2", title="Chore", project_id="pl"
    )
    await cache.add_local_person("pl", "Mira")
    found = await svc.people_for_item(item)
    assert [p.display_name for p in found.people] == ["Mira"]
    assert found.can_assign is True


async def test_people_for_synced_item_ignores_local_rows(
    svc: AggregatorService, source: _PeopleSource, cache: UnifiedCache
) -> None:
    item = await cache.upsert_item(
        id="i3", source="github", external_id="o/r#3", title="Bug", project_id="pg"
    )
    source.people["o/r"] = [_octo()]
    await svc.sync_source("github")
    found = await svc.people_for_item(item)
    assert [p.person_id for p in found.people] == ["octo"]


async def test_syncs_ask_for_a_projects_people_at_most_every_interval(
    svc: AggregatorService, source: _PeopleSource, clock: _Clock
) -> None:
    await svc.sync_source("github")
    clock.now += timedelta(minutes=1)
    await svc.sync_source("github")
    assert source.asked == 1
    clock.now += REFRESH_EVERY
    await svc.sync_source("github")
    assert source.asked == 2


async def test_a_project_that_lists_nobody_is_asked_once_by_page_views(
    svc: AggregatorService, source: _PeopleSource
) -> None:
    await svc.ensure_people_fresh("pg")
    await svc.ensure_people_fresh("pg")
    assert source.asked == 1
