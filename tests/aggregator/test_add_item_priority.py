"""add_item with a priority: stored with the item, validated first, idempotent, key-compatible."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator._idempotency import _fingerprint
from notesmcp.aggregator.item_writes import _item_request_hash
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.credentials.store import CredentialStore

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    service = AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
        clock=lambda: NOW,
    )
    yield service
    await cache.close()


async def _priority(svc: AggregatorService, item_id: object) -> str | None:
    return (await svc.cache.get_priorities([str(item_id)])).get(str(item_id))


@pytest.mark.parametrize("level", ["urgent", "high", "medium", "low"])
async def test_each_level_is_stored_with_the_new_item(svc: AggregatorService, level: str) -> None:
    item = await svc.add_item(title="t", is_task=True, priority=level)
    assert await _priority(svc, item.id) == level


async def test_without_a_priority_nothing_is_stored(svc: AggregatorService) -> None:
    item = await svc.add_item(title="t", is_task=True)
    assert await _priority(svc, item.id) is None
    assert await svc.cache.get_priorities() == {}


@pytest.mark.parametrize("bad", ["", "URGENT", "critical", "none", " high", "0"])
async def test_an_invalid_priority_is_refused_before_anything_is_created(
    svc: AggregatorService, bad: str
) -> None:
    with pytest.raises(ValidationError) as ctx:
        await svc.add_item(title="t", priority=bad)
    assert ctx.value.field == "priority"
    assert await svc.cache.count_items() == 0


async def test_an_invalid_priority_is_refused_with_a_key_too(svc: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await svc.add_item(title="t", priority="nope", idempotency_key="k")
    assert await svc.cache.count_items() == 0
    ok = await svc.add_item(title="t", priority="low", idempotency_key="k")
    assert await _priority(svc, ok.id) == "low"


async def test_a_replay_returns_the_same_item_and_keeps_its_priority(
    svc: AggregatorService,
) -> None:
    first = await svc.add_item(title="t", priority="high", idempotency_key="k")
    again = await svc.add_item(title="t", priority="high", idempotency_key="k")
    assert again.id == first.id
    assert await svc.cache.count_items() == 1
    assert await _priority(svc, first.id) == "high"


async def test_the_same_key_with_another_priority_is_a_conflict(svc: AggregatorService) -> None:
    await svc.add_item(title="t", priority="high", idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(title="t", priority="low", idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(title="t", idempotency_key="k")
    assert await svc.cache.count_items() == 1


async def test_a_replay_restores_a_priority_that_was_lost(svc: AggregatorService) -> None:
    first = await svc.add_item(title="t", priority="urgent", idempotency_key="k")
    await svc.cache.set_priority(str(first.id), None)
    again = await svc.add_item(title="t", priority="urgent", idempotency_key="k")
    assert again.id == first.id
    assert await _priority(svc, first.id) == "urgent"


async def test_a_key_stored_without_a_priority_still_replays_without_one(
    svc: AggregatorService,
) -> None:
    first = await svc.add_item(title="t", idempotency_key="old")
    again = await svc.add_item(title="t", idempotency_key="old")
    assert again.id == first.id
    assert await _priority(svc, first.id) is None


def test_the_fingerprint_without_a_priority_is_the_one_computed_before_the_field_existed() -> None:
    before = _fingerprint(
        {
            "title": "t",
            "body": "",
            "project_id": None,
            "tags": ["a"],
            "is_task": True,
            "due_at": None,
            "snoozed_until": None,
        }
    )
    after = _item_request_hash(
        title="t",
        body=None,
        project_id=None,
        tags=["A"],
        is_task=True,
        due_at=None,
        snoozed_until=None,
    )
    assert after == before


def test_the_fingerprint_changes_when_a_priority_is_given() -> None:
    kwargs = {
        "title": "t",
        "body": None,
        "project_id": None,
        "tags": (),
        "is_task": True,
        "due_at": None,
        "snoozed_until": None,
    }
    assert _item_request_hash(**kwargs) != _item_request_hash(**kwargs, priority="high")
    assert _item_request_hash(**kwargs, priority="high") != _item_request_hash(
        **kwargs, priority="low"
    )
