"""Mentions in bodies and comments: checked against the project's people, indexed, searchable."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.store import CredentialStore
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import (
    Comment,
    HealthCheck,
    ProjectPerson,
    SyncResult,
    SyncState,
)
from tests.databases import make_cache


class _GitHub(BaseSource):
    is_remote = True
    identity = ""

    def __init__(self) -> None:
        self.name = "github"
        self.people = [ProjectPerson(person_id="octo", display_name="Octo Cat")]
        self.bodies: list[str] = []
        self.comments: list[str] = []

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

    async def set_body(self, *, external_id, external_url, body) -> None:  # type: ignore[no-untyped-def]
        self.bodies.append(body)

    async def add_comment(self, *, external_id, external_url, body) -> Comment:  # type: ignore[no-untyped-def]
        self.comments.append(body)
        return Comment(author="me", body=body, created_at="2026-12-09T00:00:00+00:00")

    async def set_assignee(self, *, external_id, external_url, assignee) -> None:  # type: ignore[no-untyped-def]
        return None

    async def list_people(self, *, project_external_id: str) -> list[ProjectPerson]:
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
        project_id="pg",
    )
    await cache.upsert_item(
        id="L1", source="local", external_id=None, title="Note", project_id="pl"
    )
    agg = AggregatorService(
        cache=cache,
        sources={"github": gh},  # type: ignore[dict-item]
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    await agg.refresh_people("github")
    return agg


async def test_unknown_person_token_refused_before_write(
    svc: AggregatorService, gh: _GitHub
) -> None:
    with pytest.raises(ValidationError) as caught:
        await svc.set_body("R1", "ping @[Stranger](person:stranger)")  # type: ignore[arg-type]
    assert caught.value.field == "body"
    assert gh.bodies == []


async def test_unknown_person_in_comment_refused_before_write(
    svc: AggregatorService, gh: _GitHub
) -> None:
    with pytest.raises(ValidationError):
        await svc.add_comment("R1", "cc @[Stranger](person:stranger)")  # type: ignore[arg-type]
    assert gh.comments == []


async def test_listed_person_token_reaches_the_source(svc: AggregatorService, gh: _GitHub) -> None:
    await svc.set_body("R1", "ping @[Octo Cat](person:octo)")  # type: ignore[arg-type]
    assert gh.bodies == ["ping @[Octo Cat](person:octo)"]


async def test_local_body_mention_is_indexed_and_searchable(
    svc: AggregatorService, cache: UnifiedCache
) -> None:
    await cache.add_local_person("pl", "Mira K")
    await svc.set_body("L1", "ask @[Mira K](person:Mira K) about it")  # type: ignore[arg-type]
    assert await cache.list_items_mentioning("Mira K") == ["L1"]
    found = await svc.search('mention:"Mira K"')
    assert [str(i.id) for i in found] == ["L1"]


async def test_github_plain_login_is_indexed(svc: AggregatorService, cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="R2",
        source="github",
        external_id="o/r#2",
        title="Other",
        body="thanks @octo, see `@notme`",
        project_id="pg",
    )
    found = await svc.search("mention:octo")
    assert [str(i.id) for i in found] == ["R2"]
    assert await cache.list_items_mentioning("notme") == []


async def test_removing_the_mention_clears_the_index(
    svc: AggregatorService, cache: UnifiedCache
) -> None:
    await svc.set_body("L1", "ask @[Mira](person:Mira)")  # type: ignore[arg-type]
    await svc.set_body("L1", "asked already")  # type: ignore[arg-type]
    assert await cache.list_items_mentioning("Mira") == []


async def test_editing_a_body_keeps_a_mention_it_already_had(
    svc: AggregatorService, cache: UnifiedCache, gh: _GitHub
) -> None:
    # Synced bodies can mention people the list lacks (guests, people who left); editing
    # the rest of the body must not be refused for them, and no lookup is spent on them.
    await cache.upsert_item(
        id="R3",
        source="github",
        external_id="o/r#3",
        external_url="https://github.com/o/r/issues/3",
        title="Old",
        body="from @[Guest](person:guest-1): fix it",
        project_id="pg",
    )
    await svc.set_body("R3", "from @[Guest](person:guest-1): fix it now")  # type: ignore[arg-type]
    assert gh.bodies == ["from @[Guest](person:guest-1): fix it now"]


async def test_a_body_is_cached_in_the_form_the_source_reads_back(
    svc: AggregatorService, cache: UnifiedCache, gh: _GitHub
) -> None:
    gh.body_as_read_back = lambda body: body.replace("@[Octo Cat](person:octo)", "@octo")  # type: ignore[method-assign]
    await svc.set_body("R1", "ping @[Octo Cat](person:octo)")  # type: ignore[arg-type]
    assert gh.bodies == ["ping @[Octo Cat](person:octo)"]
    assert (await cache.get_item_row("R1") or {})["body"] == "ping @octo"
