"""Server side of A3 (claudedocs/design/A03-snooze-undo.md): unsnooze is a safe, repeatable Undo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tests.web.conftest import _build_aggregator


async def _ops(svc, item_id: str) -> list[str]:
    rows = await svc._cache.list_changes(limit=50)
    return [r["op"] for r in reversed(rows) if r["item_id"] == item_id]


async def test_s07_unsnooze_twice_changes_nothing_the_second_time() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="nap", is_task=True)
    await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=1))
    first = await svc.unsnooze(item.id)
    second = await svc.unsnooze(item.id)
    assert first.snoozed_until is None and second.snoozed_until is None
    assert second.updated_at == first.updated_at, "the second call wrote nothing"
    assert await _ops(svc, str(item.id)) == ["add_item", "snooze", "unsnooze"]


async def test_s10_unsnooze_after_the_item_was_completed_keeps_it_done() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="finish", is_task=True)
    await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=1))
    await svc.mark_done(item.id)
    woken = await svc.unsnooze(item.id)
    assert woken.snoozed_until is None and woken.done is True


async def test_s11_snooze_then_unsnooze_leaves_the_item_as_it_was() -> None:
    svc = await _build_aggregator()
    item = await svc.add_item(title="roundtrip", body="b", is_task=True)
    before = (await svc.get_item(item.id)).item
    await svc.snooze(item.id, datetime.now(UTC) + timedelta(days=2))
    await svc.unsnooze(item.id)
    after = (await svc.get_item(item.id)).item
    assert (after.title, after.body, after.done, after.snoozed_until) == (
        before.title,
        before.body,
        before.done,
        None,
    )
