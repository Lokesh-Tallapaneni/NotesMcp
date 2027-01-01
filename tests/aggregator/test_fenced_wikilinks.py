"""A key limited to some projects edits a note without breaking its links to the others."""

from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, acting_as
from tests.mcp_server._helpers import make_service


@pytest.fixture
async def svc() -> AggregatorService:
    return await make_service()


async def _limited_to(svc: AggregatorService, project_id: str) -> Actor:
    fence = await ak.expand_fence(svc.cache, [(project_id, "write")])
    return Actor(prefix="k", label="bot", scope="write", fence=fence)


async def _targets(svc: AggregatorService, item_id: str) -> set[str]:
    return {row["to_item_id"] for row in await svc.cache.list_links_from(item_id)}


async def test_a_link_to_a_hidden_note_survives_an_edit_that_still_names_it(
    svc: AggregatorService,
) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    hidden = await svc.add_item(title="Secret plan", project_id=theirs.id)
    near = await svc.add_item(title="Near", project_id=ours.id)
    note = await svc.add_item(title="Note", body="see [[Secret plan]]", project_id=ours.id)
    assert await _targets(svc, str(note.id)) == {str(hidden.id)}
    with acting_as(await _limited_to(svc, ours.id)):
        await svc.update_item(note.id, body="see [[secret  plan]] and [[Near]]")
    assert await _targets(svc, str(note.id)) == {str(hidden.id), str(near.id)}


async def test_a_link_to_a_hidden_note_goes_when_the_text_no_longer_names_it(
    svc: AggregatorService,
) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    await svc.add_item(title="Secret plan", project_id=theirs.id)
    note = await svc.add_item(title="Note", body="see [[Secret plan]]", project_id=ours.id)
    with acting_as(await _limited_to(svc, ours.id)):
        await svc.update_item(note.id, body="nothing here")
    assert await _targets(svc, str(note.id)) == set()


async def test_a_limited_key_makes_no_link_to_a_hidden_note_and_is_told_nothing_of_it(
    svc: AggregatorService,
) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    await svc.add_item(title="Secret plan", project_id=theirs.id)
    near = await svc.add_item(title="Near", project_id=ours.id)
    await svc.add_item(title="Near", project_id=theirs.id)
    with acting_as(await _limited_to(svc, ours.id)):
        note = await svc.add_item(title="Note", body="[[Secret plan]] [[Near]]", project_id=ours.id)
        warnings = await svc.wikilink_warnings(str(note.id), "[[Secret plan]] [[Near]]")
    assert await _targets(svc, str(note.id)) == {str(near.id)}
    assert warnings == ["[[Secret plan]] is not linked yet: no item has that title"]


async def test_a_limited_key_connects_a_hidden_waiting_note_without_seeing_it(
    svc: AggregatorService,
) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    hidden = await svc.add_item(title="Secret", body="[[Shared]]", project_id=theirs.id)
    with acting_as(await _limited_to(svc, ours.id)):
        made = await svc.add_item(title="Shared", project_id=ours.id)
        assert (await svc.list_links(str(made.id)))["incoming"] == []
    assert await _targets(svc, str(hidden.id)) == {str(made.id)}


async def test_a_limited_key_finds_no_hidden_item_by_its_old_title(
    svc: AggregatorService,
) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    hidden = await svc.add_item(title="Secret plan", project_id=theirs.id)
    await svc.update_item(hidden.id, title="Renamed")
    assert await svc.resolve_titles(["Secret plan"]) == {"secret plan": [str(hidden.id)]}
    with acting_as(await _limited_to(svc, ours.id)):
        assert await svc.resolve_titles(["Secret plan"]) == {"secret plan": []}


async def test_an_edit_keeps_a_link_whose_title_became_shared(svc: AggregatorService) -> None:
    first = await svc.add_item(title="Twin")
    note = await svc.add_item(title="Note", body="[[Twin]]")
    await svc.add_item(title="Twin")
    await svc.update_item(note.id, body="still [[Twin]]")
    assert await _targets(svc, str(note.id)) == {str(first.id)}


async def test_an_edit_keeps_a_link_whose_title_another_item_took(svc: AggregatorService) -> None:
    first = await svc.add_item(title="Old")
    note = await svc.add_item(title="Note", body="[[Old]]")
    await svc.update_item(first.id, title="New")
    await svc.add_item(title="Old")
    await svc.update_item(note.id, body="still [[Old]]")
    assert await _targets(svc, str(note.id)) == {str(first.id)}
    assert await svc.resolve_wikilinks(str(note.id), ["Old"]) == {"old": [str(first.id)]}


async def test_a_limited_key_is_not_told_where_a_hidden_link_stays(svc: AggregatorService) -> None:
    ours, theirs = await svc.create_project("Ours"), await svc.create_project("Theirs")
    hidden = await svc.add_item(title="Old", project_id=theirs.id)
    note = await svc.add_item(title="Note", body="[[Old]]", project_id=ours.id)
    await svc.update_item(hidden.id, title="Secret")
    with acting_as(await _limited_to(svc, ours.id)):
        made = await svc.add_item(title="Old", project_id=ours.id)
        told = await svc.title_warnings(str(made.id), "Old")
        told += await svc.wikilink_warnings(str(note.id), "[[Old]]")
    assert told == []
    assert await _targets(svc, str(note.id)) == {str(hidden.id)}
