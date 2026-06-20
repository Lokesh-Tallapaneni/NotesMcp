from __future__ import annotations

from datetime import UTC, datetime

import pytest
import pytest_asyncio

from notesmcp.core.errors import ValidationError
from notesmcp.core.models import ItemQuery
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def clock():
    _tick = 0

    def _now() -> datetime:
        nonlocal _tick
        _tick += 1
        return datetime(2026, 6, 13, 12, _tick, tzinfo=UTC)

    return _now


@pytest_asyncio.fixture
async def svc(clock) -> ItemService:
    s = ItemService(adapter=FakeAdapter(), clock=clock)
    await s.add_item(title="A")
    await s.add_item(title="B")
    return s


async def test_find_items_source_none_returns_all(svc: ItemService) -> None:
    items = await svc.find_items(ItemQuery())
    assert len(items) == 2


async def test_find_items_source_local_returns_all(svc: ItemService) -> None:
    items = await svc.find_items(ItemQuery(), source="local")
    assert len(items) == 2


async def test_find_items_source_github_raises_validation_error(svc: ItemService) -> None:
    with pytest.raises(ValidationError) as exc:
        await svc.find_items(ItemQuery(), source="github")
    assert exc.value.field == "source"


async def test_search_source_local_works(svc: ItemService) -> None:
    items = await svc.search("A", source="local")
    assert len(items) == 1


async def test_search_source_github_raises(svc: ItemService) -> None:
    with pytest.raises(ValidationError):
        await svc.search("A", source="github")
