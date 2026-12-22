"""add_item with a repeat: stored with the new task, checked first, idempotent, key-compatible."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest

from notesmcp.aggregator.item_writes import _item_request_hash
from notesmcp.aggregator.service import AggregatorService
from notesmcp.config import Settings
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.credentials.store import CredentialStore
from tests.databases import make_cache

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    cache = make_cache(":memory:")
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


async def _rule(svc: AggregatorService, item_id: object) -> str | None:
    return (await svc.cache.get_recurrences([str(item_id)])).get(str(item_id))


@pytest.mark.parametrize(
    ("phrase", "stored"),
    [("daily", "days:1"), ("every 2 weeks", "weeks:2"), ("weekdays", "weekdays:1")],
)
async def test_a_new_task_is_stored_with_its_repeat(
    svc: AggregatorService, phrase: str, stored: str
) -> None:
    item = await svc.add_item(title="t", is_task=True, repeat=phrase)
    assert await _rule(svc, item.id) == stored


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"is_task": False, "repeat": "daily"}, "only tasks can repeat"),
        ({"is_task": True, "repeat": "every fortnight please"}, ""),
        ({"is_task": True, "repeat": "every 0 days"}, ""),
    ],
)
async def test_a_repeat_that_cannot_be_kept_refuses_the_whole_create(
    svc: AggregatorService, fields: dict[str, object], reason: str
) -> None:
    for key in (None, "k"):
        with pytest.raises(ValidationError) as ctx:
            await svc.add_item(title="t", idempotency_key=key, **fields)  # type: ignore[arg-type]
        assert ctx.value.field == "repeat" and reason in str(ctx.value)
    assert await svc.cache.count_items() == 0


async def test_a_replay_returns_the_same_task_and_restores_its_repeat(
    svc: AggregatorService,
) -> None:
    first = await svc.add_item(title="t", is_task=True, repeat="weekly", idempotency_key="k")
    await svc.cache.set_recurrence(str(first.id), None)
    again = await svc.add_item(title="t", is_task=True, repeat="every week", idempotency_key="k")
    assert again.id == first.id
    assert await svc.cache.count_items() == 1
    assert await _rule(svc, first.id) == "weeks:1"


async def test_the_same_key_with_another_repeat_is_a_conflict(svc: AggregatorService) -> None:
    await svc.add_item(title="t", is_task=True, repeat="daily", idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(title="t", is_task=True, repeat="weekly", idempotency_key="k")
    with pytest.raises(ConflictError):
        await svc.add_item(title="t", is_task=True, idempotency_key="k")


def test_the_fingerprint_changes_only_when_a_repeat_is_given() -> None:
    kwargs = {
        "title": "t",
        "body": None,
        "project_id": None,
        "tags": (),
        "is_task": True,
        "due_at": None,
        "snoozed_until": None,
    }
    assert _item_request_hash(**kwargs, repeat=None) == _item_request_hash(**kwargs)
    assert _item_request_hash(**kwargs, repeat="days:1") != _item_request_hash(**kwargs)
