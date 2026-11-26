from datetime import UTC, datetime

import pytest
import pytest_asyncio

from notesmcp.core.errors import ConflictError, CycleError, NotFoundError, ValidationError
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest_asyncio.fixture
async def service() -> ItemService:
    return ItemService(
        adapter=FakeAdapter(), clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    )


async def test_create_project(service: ItemService) -> None:
    p = await service.create_project(name="Work")
    assert p.name == "Work"
    assert p.parent_id is None


async def test_a_project_name_longer_than_a_title_is_refused(service: ItemService) -> None:
    with pytest.raises(ValidationError):
        await service.create_project(name="p" * 201)
    work = await service.create_project(name="  Work  ")
    assert work.name == "Work"
    with pytest.raises(ValidationError):
        await service.rename_project(work.id, "q" * 201)


async def test_create_project_with_parent(service: ItemService) -> None:
    parent = await service.create_project(name="Work")
    child = await service.create_project(name="Backend", parent_id=parent.id)
    assert child.parent_id == parent.id


async def test_create_project_rejects_missing_parent(service: ItemService) -> None:
    with pytest.raises(NotFoundError):
        await service.create_project(name="x", parent_id="01" + "Z" * 24)  # type: ignore[arg-type]


async def test_move_project_rejects_cycle(service: ItemService) -> None:
    parent = await service.create_project(name="P")
    child = await service.create_project(name="C", parent_id=parent.id)
    with pytest.raises(CycleError):
        await service.move_project(parent.id, child.id)


async def test_rename_project(service: ItemService) -> None:
    p = await service.create_project(name="orig")
    renamed = await service.rename_project(p.id, "new")
    assert renamed.name == "new"


async def test_set_project_on_item(service: ItemService) -> None:
    p = await service.create_project(name="Work")
    item = await service.add_item(title="t")
    await service.set_project(item.id, p.id)
    assert (await service._adapter.get_item(item.id)).project_id == p.id


async def test_add_tags_and_remove_tags(service: ItemService) -> None:
    item = await service.add_item(title="t")
    await service.add_tags(item.id, ["urgent", "p1"])
    refetched = await service._adapter.get_item(item.id)
    assert len(refetched.tag_ids) == 2

    await service.remove_tags(item.id, ["urgent"])
    refetched = await service._adapter.get_item(item.id)
    assert len(refetched.tag_ids) == 1


async def test_remove_dependency(service: ItemService) -> None:
    a = await service.add_item(title="a", is_task=True)
    b = await service.add_item(title="b", is_task=True)
    await service.add_dependency(a.id, b.id)
    await service.remove_dependency(a.id, b.id)
    assert await service._adapter.list_blockers(b.id) == []


async def test_tag_name_validation(service: ItemService) -> None:
    item = await service.add_item(title="t")
    with pytest.raises(ValidationError):
        await service.add_tags(item.id, ["   "])


async def test_get_project_returns_project(service: ItemService) -> None:
    p = await service.create_project(name="Alpha")
    fetched = await service.get_project(p.id)
    assert fetched.id == p.id
    assert fetched.name == "Alpha"


async def test_get_project_raises_not_found(service: ItemService) -> None:
    with pytest.raises(NotFoundError):
        await service.get_project("01" + "Z" * 24)  # type: ignore[arg-type]


async def test_list_tags_returns_created_tags(service: ItemService) -> None:
    await service.add_item(title="t", tags=["beta", "alpha"])
    names = [t.name for t in await service.list_tags()]
    assert "alpha" in names
    assert "beta" in names


async def test_list_tags_empty_when_none(service: ItemService) -> None:
    assert await service.list_tags() == []


async def test_sibling_projects_never_share_a_name(service: ItemService) -> None:
    work = await service.create_project(name="Work")
    with pytest.raises(ConflictError, match="A project named Work already exists here"):
        await service.create_project(name=" work ")
    home = await service.create_project(name="Home")
    with pytest.raises(ConflictError):
        await service.rename_project(home.id, "WORK")
    nested = await service.create_project(name="Work", parent_id=home.id)
    with pytest.raises(ConflictError):
        await service.move_project(nested.id, None)
    await service.archive_project(work.id)
    assert (await service.create_project(name="Work")).name == "Work"
