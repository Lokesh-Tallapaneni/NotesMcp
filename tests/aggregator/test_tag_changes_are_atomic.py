"""A tag rename, merge or delete lands with its change-log entry (its undo) or not at all."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError, StaleWriteError
from tests.aggregator.test_new_tag_race import _service


@pytest.fixture
async def svc() -> AsyncIterator[AggregatorService]:
    service = await _service()
    yield service
    await service.close()


async def _tags_of(svc: AggregatorService, item_id: str) -> dict[str, str]:
    """The item's tags, name to id."""
    view = await svc.get_item(item_id)
    rows = [await svc.cache.get_tag_row(str(t)) for t in view.item.tag_ids]
    return {str(r["name"]): str(r["id"]) for r in rows if r is not None}


async def _log_fails(**_: Any) -> int:
    raise AdapterError(backend="sqlite", message="disk I/O error")


CHANGES: dict[str, Callable[[AggregatorService, str, str], Awaitable[object]]] = {
    "rename": lambda svc, tag, _other: svc.rename_tag(tag, "renamed"),
    "merge": lambda svc, tag, other: svc.merge_tags(tag, other),
    "delete": lambda svc, tag, _other: svc.delete_tag(tag),
}


@pytest.mark.parametrize("change", sorted(CHANGES))
async def test_a_tag_change_whose_log_entry_fails_changes_nothing(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    item = await svc.add_item(title="tagged", is_task=True)
    await svc.add_tags(item.id, ["errand", "home"])
    tags = await _tags_of(svc, str(item.id))
    monkeypatch.setattr(svc.cache, "record_item_change", _log_fails)
    with pytest.raises(AdapterError):
        await CHANGES[change](svc, tags["errand"], tags["home"])
    # Without its log entry the change could not be undone, so it must not have happened.
    assert await _tags_of(svc, str(item.id)) == tags


async def test_undoing_a_tag_rename_whose_mark_fails_leaves_it_renamed(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await svc.add_item(title="tagged", is_task=True)
    await svc.add_tags(item.id, ["errand"])
    tag_id = (await _tags_of(svc, str(item.id)))["errand"]
    _, change = await svc.rename_tag(tag_id, "chore")
    assert change is not None

    async def _mark_fails(*_: Any, **__: Any) -> None:
        raise AdapterError(backend="sqlite", message="disk I/O error")

    monkeypatch.setattr(svc.cache, "mark_change_reviewed", _mark_fails)
    with pytest.raises(AdapterError):
        await svc.revert_change(change)
    # The change is still offered for undo, so the tag must still carry the new name.
    assert await _tags_of(svc, str(item.id)) == {"chore": tag_id}


async def test_a_refused_assignee_write_changes_nothing(
    svc: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The assignee (kept beside the row) is written inside the gate, after its checks, so a
    write the gate refuses (an edit landed since the caller's If-Match) leaves it as it was."""
    item = await svc.add_item(title="task", is_task=True)
    await svc.set_assignee(item.id, "Asha")

    async def _refused(item_id: str, *_: Any, **__: Any) -> None:
        raise StaleWriteError(resource_id=item_id, current_updated_at="2026-12-23T10:00:00+00:00")

    monkeypatch.setattr(svc._writes, "_gated", _refused)
    with pytest.raises(StaleWriteError):
        await svc.set_assignee(item.id, "Ben")
    assert await svc.cache.get_assignees([str(item.id)]) == {str(item.id): "Asha"}
