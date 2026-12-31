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
        warnings = await svc.wikilink_warnings("[[Secret plan]] [[Near]]")
    assert await _targets(svc, str(note.id)) == {str(near.id)}
    assert warnings == ["[[Secret plan]] was not linked: no item has that title"]
