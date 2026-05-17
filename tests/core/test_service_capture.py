from datetime import UTC, datetime

import pytest
import pytest_asyncio

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def service() -> ItemService:
    adapter = FakeAdapter()
    return ItemService(adapter=adapter, clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC))


async def test_add_item_derives_title_from_body_first_line(service: ItemService) -> None:
    item = await service.add_item(body="Buy milk\n\nAnd eggs.")
    assert item.title == "Buy milk"
    assert item.body == "Buy milk\n\nAnd eggs."
    assert item.is_task is False
    assert item.archived is False


async def test_add_item_requires_title_or_body(service: ItemService) -> None:
    with pytest.raises(ValidationError) as ctx:
        await service.add_item()
    assert ctx.value.field == "title"


async def test_add_item_rejects_oversized_title(service: ItemService) -> None:
    with pytest.raises(ValidationError) as ctx:
        await service.add_item(title="x" * 201)
    assert ctx.value.field == "title"


async def test_add_item_auto_creates_tags_by_name(service: ItemService) -> None:
    item = await service.add_item(title="t", tags=["work", "p1"])
    tag_ids = {(await service._adapter.get_or_create_tag(n)).id for n in ("work", "p1")}
    assert tag_ids == item.tag_ids


async def test_add_item_rejects_unknown_project(service: ItemService) -> None:
    with pytest.raises(NotFoundError):
        await service.add_item(title="t", project_id="01" + "Z" * 24)  # type: ignore[arg-type]


async def test_update_item_replaces_specified_fields(service: ItemService) -> None:
    item = await service.add_item(title="orig")
    updated = await service.update_item(item.id, title="new", body="body")
    assert updated.title == "new"
    assert updated.body == "body"
    assert updated.updated_at >= item.updated_at


async def test_set_body_only_changes_body(service: ItemService) -> None:
    item = await service.add_item(title="orig", body="b1")
    updated = await service.set_body(item.id, "b2")
    assert updated.title == "orig"
    assert updated.body == "b2"


async def test_archive_item_sets_archived_flag(service: ItemService) -> None:
    item = await service.add_item(title="t")
    await service.archive_item(item.id)
    refetched = await service._adapter.get_item(item.id)
    assert refetched.archived is True
