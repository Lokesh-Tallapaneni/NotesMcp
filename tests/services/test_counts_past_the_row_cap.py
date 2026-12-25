"""Project figures and "accept all" cover every row, not just the first page."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import inbox, projects
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_project_counts_hold_past_the_row_cap(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(projects, "TASK_ROW_CAP", 3)
    project = await agg.create_project("Big")
    for n in range(5):
        await agg.add_item(title=f"t{n}", is_task=True, project_id=project.id)
    done = await agg.add_item(title="done", is_task=True, project_id=project.id)
    await agg.mark_done(done.id)
    counts = (await projects.project_view(agg, str(project.id)))["counts"]
    assert (counts["total"], counts["done"]) == (6, 1)


async def test_the_burnup_and_notes_hold_past_the_row_cap(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Before, both were built from the first rows only, so they disagreed with the counts.
    monkeypatch.setattr(projects, "TASK_ROW_CAP", 3)
    project = await agg.create_project("Big")
    for n in range(4):
        await agg.add_item(title=f"t{n}", is_task=True, project_id=project.id)
    for n in range(3):
        finished = await agg.add_item(title=f"d{n}", is_task=True, project_id=project.id)
        await agg.mark_done(finished.id)
    note = await agg.add_item(title="Plan", project_id=project.id)
    view = await projects.project_view(agg, str(project.id))
    now = view["burnup"][-1]
    counts = view["counts"]
    assert (now["scope"], now["done"]) == (7, 3) == (counts["total"], counts["done"])
    assert [n["id"] for n in view["notes"]] == [str(note.id)]
    assert len(view["tasks"]) == 3 and not any(t["done"] for t in view["tasks"])


async def test_accept_all_clears_more_than_one_batch(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inbox, "MAX_REVIEW_ROWS", 2)
    for n in range(5):
        await agg.cache.record_item_change(
            item_id=f"i{n}",
            op="update_item",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"title": ["a", "b"]},
        )
    assert len(await inbox.accept_all(agg)) == 5
    assert await agg.cache.count_unreviewed_changes() == 0


async def test_accept_all_up_to_a_change_leaves_newer_ones_for_review(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inbox, "MAX_REVIEW_ROWS", 2)
    ids = [
        await agg.cache.record_item_change(
            item_id=f"i{n}",
            op="update_item",
            actor_prefix="k",
            actor_label="agent",
            request_id=None,
            by_agent=True,
            diff={"title": ["a", "b"]},
        )
        for n in range(5)
    ]
    # The person saw the first four; the fifth arrived after the list loaded.
    assert await inbox.accept_all(agg, up_to_id=ids[3]) == ids[3::-1]
    assert await agg.cache.count_unreviewed_changes() == 1


async def test_accept_all_refuses_a_cutoff_that_is_not_a_change_id(agg: AggregatorService) -> None:
    with pytest.raises(ValidationError):
        await inbox.accept_all(agg, up_to_id=0)


async def test_accept_all_answers_newest_first_when_a_change_arrives_between_batches(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(inbox, "MAX_REVIEW_ROWS", 2)
    batches = iter([[5, 4], [6]])

    async def accept(self: object, *, limit: int, up_to_id: int | None = None) -> list[int]:
        return next(batches)

    monkeypatch.setattr(type(agg.cache), "accept_unreviewed_changes", accept)
    assert await inbox.accept_all(agg) == [6, 5, 4]
