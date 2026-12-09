"""Idempotent item and project creates: replay window, payload checks, namespaces, races."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.credentials.store import CredentialStore

START = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


async def _service(clock: _Clock, settings: Settings) -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    return AggregatorService(
        cache=cache,
        sources={},
        settings=settings,
        credential_store=CredentialStore(cache=cache, master_key=None),
        clock=clock,
    )


@pytest.fixture
def clock() -> _Clock:
    return _Clock()


@pytest.fixture
async def svc(clock: _Clock) -> AsyncIterator[AggregatorService]:
    service = await _service(clock, Settings())
    yield service
    await service.cache.close()


async def _count_items(svc: AggregatorService) -> int:
    return await svc.cache.count_items()


async def _count_projects(svc: AggregatorService) -> int:
    return len(await svc.cache.list_project_rows())


async def test_item_key_replayed_within_the_window_returns_the_same_item(
    svc: AggregatorService, clock: _Clock
) -> None:
    first = await svc.add_item(title="buy milk", idempotency_key="k")
    clock.now = START + timedelta(days=30) - timedelta(seconds=1)
    again = await svc.add_item(title="buy milk", idempotency_key="k")
    assert again.id == first.id
    assert await _count_items(svc) == 1


async def test_item_key_past_the_window_has_expired_and_creates_a_new_item(
    svc: AggregatorService, clock: _Clock
) -> None:
    first = await svc.add_item(title="buy milk", idempotency_key="k")
    clock.now = START + timedelta(days=30, seconds=1)
    later = await svc.add_item(title="buy milk", idempotency_key="k")
    assert later.id != first.id
    clock.now += timedelta(days=1)
    assert (await svc.add_item(title="buy milk", idempotency_key="k")).id == later.id


@pytest.mark.parametrize(("age_days", "same"), [(6, True), (8, False)])
async def test_window_follows_the_ttl_setting(clock: _Clock, age_days: int, same: bool) -> None:
    svc = await _service(clock, Settings(idempotency_ttl_days=7))
    try:
        first = await svc.add_item(title="t", idempotency_key="k")
        clock.now = START + timedelta(days=age_days)
        again = await svc.add_item(title="t", idempotency_key="k")
        assert (again.id == first.id) is same
    finally:
        await svc.cache.close()


async def test_without_a_key_every_create_makes_a_new_item(svc: AggregatorService) -> None:
    a = await svc.add_item(title="same")
    b = await svc.add_item(title="same")
    assert a.id != b.id


async def test_item_key_reused_with_different_content_is_a_conflict(
    svc: AggregatorService,
) -> None:
    await svc.add_item(title="buy milk", tags=["home"], idempotency_key="k")
    with pytest.raises(ConflictError, match="already used for a different item request"):
        await svc.add_item(title="buy bread", tags=["home"], idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(title="buy milk", tags=["home"], is_task=True, idempotency_key="k")
    assert await _count_items(svc) == 1


async def test_item_fingerprint_ignores_title_whitespace_and_tag_order_and_case(
    svc: AggregatorService,
) -> None:
    first = await svc.add_item(title="plan", tags=["b", "a"], idempotency_key="k")
    again = await svc.add_item(title="  plan ", tags=["A", "b", "a"], idempotency_key="k")
    assert again.id == first.id


async def test_item_fingerprint_counts_body_whitespace(svc: AggregatorService) -> None:
    await svc.add_item(body="line\n", idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(body="line", idempotency_key="k")


async def test_project_key_replayed_returns_the_same_project(svc: AggregatorService) -> None:
    first = await svc.create_project("Q3", idempotency_key="p")
    again = await svc.create_project(" Q3 ", idempotency_key="p")
    assert again.id == first.id
    assert await _count_projects(svc) == 1


async def test_projects_with_different_keys_are_both_created(svc: AggregatorService) -> None:
    # Different names: two same-named siblings are refused whatever the key.
    a = await svc.create_project("Q3", idempotency_key="p1")
    b = await svc.create_project("Q4", idempotency_key="p2")
    assert a.id != b.id
    assert await _count_projects(svc) == 2


async def test_project_key_reused_for_another_project_is_a_conflict(
    svc: AggregatorService,
) -> None:
    parent = await svc.create_project("Parent")
    await svc.create_project("Q3", idempotency_key="p")
    with pytest.raises(ConflictError, match="already used for a different project request"):
        await svc.create_project("Q4", idempotency_key="p")
    with pytest.raises(ConflictError):
        await svc.create_project("Q3", parent.id, idempotency_key="p")
    assert await _count_projects(svc) == 2


async def test_project_key_past_the_window_creates_a_new_project(
    svc: AggregatorService, clock: _Clock
) -> None:
    first = await svc.create_project("Q3", idempotency_key="p")
    clock.now = START + timedelta(days=31)
    # The same name again would be a same-named sibling, so the expired key makes a new project
    # under another parent.
    parent = await svc.create_project("Later")
    assert (await svc.create_project("Q3", parent.id, idempotency_key="p")).id != first.id


async def test_item_and_project_keys_with_the_same_string_do_not_collide(
    svc: AggregatorService,
) -> None:
    project = await svc.create_project("Q3", idempotency_key="shared")
    item = await svc.add_item(title="note", idempotency_key="shared")
    assert str(item.id) != str(project.id)
    assert (await svc.add_item(title="note", idempotency_key="shared")).id == item.id
    assert (await svc.create_project("Q3", idempotency_key="shared")).id == project.id


@pytest.mark.parametrize("key", ["", "   ", "x" * 201])
async def test_invalid_keys_are_rejected_before_anything_is_created(
    svc: AggregatorService, key: str
) -> None:
    with pytest.raises(ValidationError):
        await svc.add_item(title="t", idempotency_key=key)
    with pytest.raises(ValidationError):
        await svc.create_project("p", idempotency_key=key)
    assert (await _count_items(svc), await _count_projects(svc)) == (0, 0)


async def test_key_of_200_characters_is_accepted(svc: AggregatorService) -> None:
    key = "x" * 200
    first = await svc.create_project("p", idempotency_key=key)
    assert (await svc.create_project("p", idempotency_key=key)).id == first.id


async def test_concurrent_project_creates_with_one_key_make_one_project(
    svc: AggregatorService,
) -> None:
    made = await asyncio.gather(
        *[svc.create_project("Q3", idempotency_key="race") for _ in range(5)]
    )
    assert len({p.id for p in made}) == 1
    assert await _count_projects(svc) == 1


async def test_concurrent_item_creates_with_one_key_make_one_item(svc: AggregatorService) -> None:
    made = await asyncio.gather(
        *[svc.add_item(title="r", idempotency_key="race") for _ in range(5)]
    )
    assert len({i.id for i in made}) == 1
    assert await _count_items(svc) == 1


class _Crash(Exception):
    """Stands in for the process dying while the key is saved."""


def _crash_on_the_next_key_save(svc: AggregatorService, monkeypatch: pytest.MonkeyPatch) -> None:
    real = svc.cache.record_idempotency_key

    async def crash_once(**kwargs: object) -> None:
        monkeypatch.setattr(svc.cache, "record_idempotency_key", real)
        raise _Crash

    monkeypatch.setattr(svc.cache, "record_idempotency_key", crash_once)


async def test_a_crash_before_the_item_key_is_saved_keeps_no_item(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _crash_on_the_next_key_save(svc, monkeypatch)
    with pytest.raises(_Crash):
        await svc.add_item(title="x", tags=["t"], priority="high", idempotency_key="k2")
    assert await _count_items(svc) == 0
    await svc.add_item(title="x", tags=["t"], priority="high", idempotency_key="k2")
    assert await _count_items(svc) == 1


async def test_a_crash_before_the_project_key_is_saved_keeps_no_project(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    _crash_on_the_next_key_save(svc, monkeypatch)
    with pytest.raises(_Crash):
        await svc.create_project("Q4", idempotency_key="p2")
    assert await _count_projects(svc) == 0
    await svc.create_project("Q4", idempotency_key="p2")
    assert await _count_projects(svc) == 1


async def test_a_crash_before_a_run_once_key_is_saved_keeps_nothing(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def create() -> tuple[str, str]:
        view = await svc.cache.save_view("tasks", "Mine", {"group": "project"})
        assert view is not None
        return str(view["id"]), "{}"

    _crash_on_the_next_key_save(svc, monkeypatch)
    with pytest.raises(_Crash):
        await svc.run_once("saved_view", "v1", {"name": "Mine"}, create)
    assert await svc.cache.list_saved_views() == []
    await svc.run_once("saved_view", "v1", {"name": "Mine"}, create)
    assert len(await svc.cache.list_saved_views()) == 1


async def test_a_key_recorded_before_fingerprints_matches_any_repeat(
    svc: AggregatorService,
) -> None:
    item = await svc.add_item(title="old")
    conn = svc.cache._require_conn()
    await conn.execute(
        "INSERT INTO idempotency_keys (kind, key, target_id, request_hash, created_at) "
        "VALUES ('item', 'legacy', ?, NULL, ?)",
        (str(item.id), START.isoformat()),
    )
    assert (await svc.add_item(title="anything", idempotency_key="legacy")).id == item.id


async def test_purging_an_archived_item_forgets_its_key(svc: AggregatorService) -> None:
    item = await svc.add_item(title="x", idempotency_key="k")
    await svc.archive_item(item.id)
    await svc.cache.delete_archived_items([str(item.id)])
    assert (await svc.add_item(title="x", idempotency_key="k")).id != item.id


async def test_tags_given_as_a_generator_reach_the_item(svc: AggregatorService) -> None:
    item = await svc.add_item(title="g", tags=(t for t in ["x", "y"]), idempotency_key="gen")
    assert len(item.tag_ids) == 2


async def test_keys_are_scoped_per_api_key(svc: AggregatorService) -> None:
    from notesmcp.security.scope import Actor, acting_as

    with acting_as(Actor(prefix="nmk_a", label="a", scope="write")):
        first = await svc.add_item(title="A's note", idempotency_key="k1")
    with acting_as(Actor(prefix="nmk_b", label="b", scope="write")):
        other = await svc.add_item(title="B's note", idempotency_key="k1")
    assert other.id != first.id and other.title == "B's note"


async def test_the_same_api_key_still_replays_and_refuses_other_content(
    svc: AggregatorService,
) -> None:
    from notesmcp.security.scope import Actor, acting_as

    with acting_as(Actor(prefix="nmk_a", label="a", scope="write")):
        first = await svc.add_item(title="A", idempotency_key="k1")
        again = await svc.add_item(title="A", idempotency_key="k1")
        with pytest.raises(ConflictError):
            await svc.add_item(title="different", idempotency_key="k1")
    assert again.id == first.id
