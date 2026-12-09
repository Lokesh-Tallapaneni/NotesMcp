"""Writes by a fenced key stay inside its projects; outside them the target looks missing."""

from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.write_gate import parent_for_write
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, ScopeError, acting_as
from tests.mcp_server._helpers import make_service


async def _actor(svc: AggregatorService, roots: list[tuple[str, str]]) -> Actor:
    fence = await ak.expand_fence(svc.cache, roots)
    return Actor(prefix="k", label="bot", scope="write", fence=fence)


@pytest.fixture
async def svc() -> AggregatorService:
    return await make_service()


async def test_create_without_project_goes_to_single_fence_project(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    home = await svc.create_project("Home")
    with acting_as(await _actor(svc, [(acme.id, "write"), (home.id, "read")])):
        item = await svc.add_item(title="idea")
    assert item.project_id == acme.id


async def test_create_without_project_refused_with_two_projects(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    home = await svc.create_project("Home")
    with (
        acting_as(await _actor(svc, [(acme.id, "write"), (home.id, "write")])),
        pytest.raises(ValidationError) as err,
    ):
        await svc.add_item(title="idea")
    assert err.value.details()["field"] == "project_id"


async def test_create_in_project_outside_fence_not_found(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    other = await svc.create_project("Other")
    with (
        acting_as(await _actor(svc, [(acme.id, "write")])),
        pytest.raises(NotFoundError, match=f"project not found: {other.id}"),
    ):
        await svc.add_item(title="idea", project_id=other.id)


async def test_move_out_of_fence_not_found(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    other = await svc.create_project("Other")
    item = await svc.add_item(title="t", project_id=acme.id)
    with (
        acting_as(await _actor(svc, [(acme.id, "write")])),
        pytest.raises(NotFoundError),
    ):
        await svc.set_project(item.id, other.id)
    assert (await svc.cache.get_item_row(str(item.id)) or {})["project_id"] == acme.id


async def test_edit_outside_fence_not_found_and_unchanged(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    other = await svc.create_project("Other")
    item = await svc.add_item(title="theirs", project_id=other.id)
    with (
        acting_as(await _actor(svc, [(acme.id, "write")])),
        pytest.raises(NotFoundError, match=f"item not found: {item.id}"),
    ):
        await svc.update_item(ItemId(str(item.id)), title="mine")
    assert (await svc.cache.get_item_row(str(item.id)) or {})["title"] == "theirs"


async def test_read_only_project_refuses_write(svc: AggregatorService) -> None:
    home = await svc.create_project("Home")
    item = await svc.add_item(title="t", project_id=home.id)
    with acting_as(await _actor(svc, [(home.id, "read")])), pytest.raises(ScopeError):
        await svc.update_item(ItemId(str(item.id)), title="changed")


async def test_new_project_goes_under_the_fence_root(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    with acting_as(await _actor(svc, [(acme.id, "write")])):
        child = await svc.create_project("Web")
    assert child.parent_id == acme.id


async def test_sub_project_cannot_be_moved_to_the_top(svc: AggregatorService) -> None:
    acme = await svc.create_project("Acme")
    web = await svc.create_project("Web", acme.id)
    with acting_as(await _actor(svc, [(acme.id, "write")])):
        assert parent_for_write(None, str(acme.id)) is None  # a root may sit anywhere
        with pytest.raises(ValidationError):
            await svc.update_project(ProjectId(str(web.id)), parent_id=None)
