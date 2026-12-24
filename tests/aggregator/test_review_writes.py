"""Aggregator review, bugs B1 to B3: lost updates, an unenriched return value, naive timestamps.

See claudedocs/aggregator-review.md. Each test reproduces the claim on the code as it was.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from notesmcp.aggregator.archive_purge import purge_items
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AlreadyReviewedError, ConflictError, NotFoundError
from notesmcp.core.ids import ItemId, ProjectId
from notesmcp.security.scope import Actor, acting_as
from tests.web.conftest import _build_aggregator

Op = Callable[[AggregatorService, str], Awaitable[object]]


async def _race_with_an_edit(svc: AggregatorService, item_id: str, op: Op) -> None:
    """Hold ``op`` right after it has read its row, edit the title, then let ``op`` finish."""
    writes = svc._writes
    original = writes._require_local
    entered, gate = asyncio.Event(), asyncio.Event()
    first = True

    async def gated(target: str) -> dict:  # type: ignore[type-arg]
        nonlocal first
        row = await original(target)
        if first:
            first = False
            entered.set()
            await gate.wait()
        return row

    writes._require_local = gated  # type: ignore[method-assign]
    try:
        running = asyncio.create_task(op(svc, item_id))
        await entered.wait()
        edit = asyncio.create_task(svc.update_item(item_id, title="edited"))
        await asyncio.wait({edit}, timeout=0.3)  # done at once unless op holds the write lock
        gate.set()
        await asyncio.gather(running, edit)
    finally:
        writes._require_local = original  # type: ignore[method-assign]


def _future() -> datetime:
    return datetime.now(UTC) + timedelta(days=2)


async def _snooze(svc: AggregatorService, item_id: str) -> object:
    return await svc.snooze(item_id, _future())  # type: ignore[arg-type]


async def _unsnooze(svc: AggregatorService, item_id: str) -> object:
    return await svc.unsnooze(item_id)


async def _add_tags(svc: AggregatorService, item_id: str) -> object:
    return await svc.add_tags(item_id, ["fresh"])  # type: ignore[arg-type]


async def _remove_tags(svc: AggregatorService, item_id: str) -> object:
    return await svc.remove_tags(item_id, ["old"])  # type: ignore[arg-type]


async def _set_project(svc: AggregatorService, item_id: str) -> object:
    project = await svc.create_project("Team")
    return await svc.set_project(item_id, ProjectId(str(project.id)))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "op",
    [_snooze, _unsnooze, _add_tags, _remove_tags, _set_project],
    ids=["snooze", "unsnooze", "add_tags", "remove_tags", "set_project"],
)
async def test_b1_a_concurrent_edit_is_not_overwritten_by_another_write(op: Op) -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="original", is_task=True, tags=["old"])
    await svc.snooze(item.id, _future())  # so that unsnooze has something to clear
    await _race_with_an_edit(svc, str(item.id), op)
    row = await svc.cache.get_item_row(str(item.id))
    assert row is not None and row["title"] == "edited"


async def test_b2_update_item_returns_the_tag_ids_like_its_siblings() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="tagged", tags=["alpha"])
    updated = await svc.update_item(item.id, title="renamed")
    siblings = await svc.add_tags(item.id, ["alpha"])
    assert siblings.tag_ids, "the sibling returns its tags"
    assert updated.tag_ids == siblings.tag_ids


def _naive_future() -> str:
    return (datetime.now(UTC) + timedelta(days=30)).replace(tzinfo=None).isoformat()


async def test_b3_reverting_a_naive_snooze_does_not_crash() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="legacy", is_task=True)
    await svc._writes._apply_side(item.id, {"snoozed_until": [_naive_future(), None]}, 0)


async def test_b3_reverting_a_naive_due_date_does_not_crash() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="legacy", is_task=True)
    await svc._writes._apply_side(item.id, {"due_at": [_naive_future(), None]}, 0)


async def test_b4_planned_today_judges_a_snooze_by_the_instant_not_the_text() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="planned", is_task=True)
    soon = datetime.now(UTC) + timedelta(minutes=30)
    await svc.snooze(item.id, soon.astimezone(timezone(timedelta(hours=-6))))
    await svc.cache.set_plan(str(item.id), svc.local_day.today().isoformat())
    buckets = await svc.today()
    assert str(item.id) not in {str(i.id) for i in buckets.planned_today}, "still snoozed"


async def _aged(svc: AggregatorService, title: str, updated_at: str) -> str:
    item = await svc.add_item(title=title, is_task=True)
    conn = svc.cache._require_conn()
    await conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (updated_at, str(item.id)))
    return str(item.id)


async def test_b5_stale_open_tasks_returns_every_stale_task_up_to_the_limit() -> None:
    svc = await _build_aggregator()
    old = (datetime.now(UTC) - timedelta(days=40)).isoformat()
    fresh = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    stale = {await _aged(svc, f"stale {n}", old) for n in range(3)}
    for n in range(30):
        await _aged(svc, f"fresh {n}", fresh)
    found = await svc.stale_open_tasks(14, limit=3)
    assert {str(i.id) for i in found} == stale


def _hours_from_now(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


@pytest.mark.parametrize(
    ("before", "after", "side"),
    [
        pytest.param(-1, 48, 0, id="undo-restored-a-snooze-that-ran-out"),
        pytest.param(None, -1, 1, id="put-back-a-snooze-that-ran-out"),
    ],
)
async def test_a_snooze_that_ran_out_matches_the_cleared_snooze_it_became(
    before: float | None, after: float, side: int
) -> None:
    # Applying a side clears a snooze that has run out; checking that side must accept that.
    svc = await _build_aggregator()
    item = await svc.add_item(title="snoozed", is_task=True)
    sides = [None if h is None else _hours_from_now(h) for h in (before, after)]
    diff = {"snoozed_until": sides}
    await svc._writes._apply_side(item.id, diff, side)
    await svc._writes._require_side(item.id, diff, side, "by hand")


async def test_a_different_future_snooze_still_blocks_an_undo() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="snoozed", is_task=True)
    await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=5))
    diff = {"snoozed_until": [_hours_from_now(24), _hours_from_now(48)]}
    with pytest.raises(ConflictError, match="snoozed_until"):
        await svc._writes._require_side(item.id, diff, 1, "by hand")


async def test_a_kept_change_can_go_back_to_review_without_touching_the_item() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="Plan", is_task=True)
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await svc.update_item(item.id, title="Agent plan")
    [change] = await svc.cache.list_changes(limit=5, pending_review=True)
    await svc.accept_change(int(change["id"]))
    # An edit made since does not matter: the kept change stays applied, only its review reopens.
    await svc.update_item(item.id, title="My plan")
    await svc.restore_change(int(change["id"]))
    assert await svc.cache.count_unreviewed_changes() == 1
    assert (await svc.get_item(item.id)).item.title == "My plan"
    with pytest.raises(ConflictError):
        await svc.restore_change(int(change["id"]))  # it already waits in Review


async def _kept_title_change(svc: AggregatorService) -> tuple[ItemId, int]:
    item = await svc.add_item(title="Plan", is_task=True)
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await svc.update_item(item.id, title="Agent plan")
    [change] = await svc.cache.list_changes(limit=1, pending_review=True)
    return item.id, int(change["id"])


async def test_an_old_undo_never_takes_back_a_newer_decision() -> None:
    svc = await _build_aggregator()
    item_id, change = await _kept_title_change(svc)
    await svc.revert_change(change)
    with pytest.raises(AlreadyReviewedError):
        await svc.restore_change(change, "accepted")  # the Undo of a Keep that no longer stands
    assert (await svc.get_item(item_id)).item.title == "Plan"
    await svc.restore_change(change, "reverted")
    assert (await svc.get_item(item_id)).item.title == "Agent plan"


async def test_a_kept_change_of_a_purged_item_stays_out_of_review() -> None:
    svc = await _build_aggregator()
    item_id, change = await _kept_title_change(svc)
    await svc.accept_change(change)
    await svc.archive_item(item_id)
    await purge_items(svc, [str(item_id)])
    with pytest.raises(NotFoundError):
        await svc.restore_change(change)
    assert await svc.cache.count_unreviewed_changes() == 0
