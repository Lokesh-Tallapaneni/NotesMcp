"""Assignee writes take a person of the item's project; local names join the project's People."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import HealthCheck, ProjectPerson, SyncResult, SyncState
from tests.databases import make_cache


class _GitHub(BaseSource):
    is_remote = True
    identity = "me"

    def __init__(self) -> None:
        self.name = "github"
        self.people: list[ProjectPerson] = []
        self.assigned: list[str | None] = []
        self.listed = 0

    async def sync(self, *, since, identity):  # type: ignore[no-untyped-def]
        return SyncResult(items_upserted=0, items_deleted=0, duration_ms=0, outcome="ok")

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
        self.assigned.append(assignee)

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
        self.listed += 1
        return list(self.people)


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.fixture
def gh() -> _GitHub:
    return _GitHub()


@pytest.fixture
async def svc(cache: UnifiedCache, gh: _GitHub) -> AggregatorService:
    await cache.upsert_project(id="pg", source="github", external_id="o/r", name="o/r")
    await cache.upsert_project(id="pl", source="local", external_id=None, name="Home")
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="o/r#1",
        external_url="https://github.com/o/r/issues/1",
        title="Bug",
        is_task=True,
        project_id="pg",
        raw_payload=json.dumps({"assignee": {"displayName": "old", "uniqueName": "old"}}),
    )
    await cache.upsert_item(
        id="L1", source="local", external_id=None, title="Chore", is_task=True, project_id="pl"
    )
    return AggregatorService(
        cache=cache,
        sources={"github": gh},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


async def test_synced_assign_unknown_id_refused_before_write(
    svc: AggregatorService, gh: _GitHub
) -> None:
    gh.people = [ProjectPerson(person_id="octo", display_name="Octo Cat")]
    await svc.refresh_people("github")
    with pytest.raises(ValidationError) as caught:
        await svc.check_provider_writes("R1", ["set_assignee"], assignee="stranger")  # type: ignore[arg-type]
    assert caught.value.field == "assignee"
    assert gh.assigned == []


async def test_synced_assign_refreshes_once_when_list_lacks_the_person(
    svc: AggregatorService, gh: _GitHub
) -> None:
    await svc.refresh_people("github")
    gh.people = [ProjectPerson(person_id="octo", display_name="Octo Cat")]
    before = gh.listed
    item = await svc.set_assignee("R1", "octo")  # type: ignore[arg-type]
    assert gh.listed == before + 1
    assert gh.assigned == ["octo"]
    assert (item.assignee, item.assignee_id) == ("Octo Cat", "octo")


async def test_synced_assign_takes_the_listed_spelling(svc: AggregatorService, gh: _GitHub) -> None:
    gh.people = [ProjectPerson(person_id="Octo", display_name="Octo")]
    await svc.refresh_people("github")
    await svc.set_assignee("R1", "octo")  # type: ignore[arg-type]
    assert gh.assigned == ["Octo"]


async def test_upstream_reassignment_shows_after_our_write(
    svc: AggregatorService, gh: _GitHub, cache: UnifiedCache
) -> None:
    gh.people = [ProjectPerson(person_id="octo", display_name="Octo Cat")]
    await svc.refresh_people("github")
    await svc.set_assignee("R1", "octo")  # type: ignore[arg-type]
    # The next sync writes what the source now says: someone else took it upstream.
    await cache.upsert_item(
        id="R1",
        source="github",
        external_id="o/r#1",
        title="Bug",
        is_task=True,
        project_id="pg",
        raw_payload=json.dumps({"assignee": {"displayName": "Asha", "uniqueName": "asha"}}),
    )
    item = await svc.get_item("R1")  # type: ignore[arg-type]
    assert item.item.assignee == "Asha"


async def test_local_assign_new_name_joins_project_people(
    svc: AggregatorService, cache: UnifiedCache
) -> None:
    item = await svc.set_assignee("L1", "Mira")  # type: ignore[arg-type]
    assert (item.assignee, item.assignee_id) == ("Mira", "Mira")
    assert [p.person_id for p in await cache.list_project_people("pl")] == ["Mira"]
    await svc.set_assignee("L1", "mira")  # type: ignore[arg-type]
    assert [p.person_id for p in await cache.list_project_people("pl")] == ["Mira"]


async def test_item_response_carries_assignee_id(svc: AggregatorService) -> None:
    item = await svc.get_item("R1")  # type: ignore[arg-type]
    assert (item.item.assignee, item.item.assignee_id) == ("old", "old")


async def test_synced_assign_takes_the_detail_a_payload_stores(
    svc: AggregatorService, gh: _GitHub
) -> None:
    # Some sources store an assignee by email; Undo and agents send that back as assignee_id.
    gh.people = [ProjectPerson(person_id="u-1", display_name="Ana Lima", detail="ana@example.com")]
    await svc.refresh_people("github")
    await svc.set_assignee("R1", "Ana@Example.com")  # type: ignore[arg-type]
    assert gh.assigned == ["u-1"]
    assert gh.listed == 1  # matched from the stored list; no lookup for the write
