from datetime import UTC, datetime

import pytest

from notesmcp.core.errors import CycleError, NotFoundError, ValidationError
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


@pytest.fixture
def service() -> ItemService:
    return ItemService(
        adapter=FakeAdapter(), clock=lambda: datetime(2026, 5, 17, 12, 0, tzinfo=UTC)
    )


def test_create_project(service: ItemService) -> None:
    p = service.create_project(name="Work")
    assert p.name == "Work"
    assert p.parent_id is None


def test_create_project_with_parent(service: ItemService) -> None:
    parent = service.create_project(name="Work")
    child = service.create_project(name="Backend", parent_id=parent.id)
    assert child.parent_id == parent.id


def test_create_project_rejects_missing_parent(service: ItemService) -> None:
    with pytest.raises(NotFoundError):
        service.create_project(name="x", parent_id="01" + "Z" * 24)  # type: ignore[arg-type]


def test_move_project_rejects_cycle(service: ItemService) -> None:
    parent = service.create_project(name="P")
    child = service.create_project(name="C", parent_id=parent.id)
    with pytest.raises(CycleError):
        service.move_project(parent.id, child.id)


def test_rename_project(service: ItemService) -> None:
    p = service.create_project(name="orig")
    renamed = service.rename_project(p.id, "new")
    assert renamed.name == "new"


def test_set_project_on_item(service: ItemService) -> None:
    p = service.create_project(name="Work")
    item = service.add_item(title="t")
    service.set_project(item.id, p.id)
    assert service._adapter.get_item(item.id).project_id == p.id


def test_add_tags_and_remove_tags(service: ItemService) -> None:
    item = service.add_item(title="t")
    service.add_tags(item.id, ["urgent", "p1"])
    refetched = service._adapter.get_item(item.id)
    assert len(refetched.tag_ids) == 2

    service.remove_tags(item.id, ["urgent"])
    refetched = service._adapter.get_item(item.id)
    assert len(refetched.tag_ids) == 1


def test_remove_dependency(service: ItemService) -> None:
    a = service.add_item(title="a", is_task=True)
    b = service.add_item(title="b", is_task=True)
    service.add_dependency(a.id, b.id)
    service.remove_dependency(a.id, b.id)
    assert service._adapter.list_blockers(b.id) == []


def test_tag_name_validation(service: ItemService) -> None:
    item = service.add_item(title="t")
    with pytest.raises(ValidationError):
        service.add_tags(item.id, ["   "])


def test_get_project_returns_project(service: ItemService) -> None:
    p = service.create_project(name="Alpha")
    fetched = service.get_project(p.id)
    assert fetched.id == p.id
    assert fetched.name == "Alpha"


def test_get_project_raises_not_found(service: ItemService) -> None:
    with pytest.raises(NotFoundError):
        service.get_project("01" + "Z" * 24)  # type: ignore[arg-type]


def test_list_tags_returns_created_tags(service: ItemService) -> None:
    service.add_item(title="t", tags=["beta", "alpha"])
    names = [t.name for t in service.list_tags()]
    assert "alpha" in names
    assert "beta" in names


def test_list_tags_empty_when_none(service: ItemService) -> None:
    assert service.list_tags() == []
