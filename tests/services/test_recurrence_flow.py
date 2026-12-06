"""E1 (design E01): completing a repeating task creates the next one; reopening takes it back."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.services import recurrence
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _open_tasks(agg: AggregatorService, title: str) -> list[dict[str, object]]:
    rows = await agg.cache.find_item_rows(is_task=True, done=False, limit=50)
    return [r for r in rows if r["title"] == title]


async def test_s01_completing_creates_the_next_occurrence_with_the_same_details(
    agg: AggregatorService,
) -> None:
    home = await agg.create_project("Home")
    due = datetime.now(UTC) + timedelta(days=1)
    task = await agg.add_item(
        title="Pay electricity",
        body="Account 42",
        is_task=True,
        project_id=home.id,
        tags=["bills"],
        due_at=due,
        priority="high",
    )
    await recurrence.set_recurrence(agg, str(task.id), "monthly")
    await agg.mark_done(task.id)
    (follow_up,) = await _open_tasks(agg, "Pay electricity")
    assert follow_up["id"] != str(task.id) and follow_up["body"] == "Account 42"
    assert follow_up["project_id"] == str(home.id)
    assert datetime.fromisoformat(str(follow_up["due_at"])) > due + timedelta(days=27)
    key = str(follow_up["id"])
    assert (await agg.cache.get_recurrences([key])) == {key: "months:1"}
    assert (await agg.cache.get_priorities([key]))[key] == "high"
    fresh = await agg.get_item(follow_up["id"])  # type: ignore[arg-type]
    assert fresh.tag_names == ("bills",)


async def test_s02_completing_twice_creates_only_one_follow_up(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Water plants", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "every 3 days")
    await agg.mark_done(task.id)
    await agg.mark_done(task.id)
    assert len(await _open_tasks(agg, "Water plants")) == 1


async def test_s03_a_task_without_a_due_date_repeats_from_today(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Stretch", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "daily")
    await agg.mark_done(task.id)
    (follow_up,) = await _open_tasks(agg, "Stretch")
    assert datetime.fromisoformat(str(follow_up["due_at"])) > datetime.now(UTC)


async def test_s04_reopening_withdraws_the_follow_up_and_a_second_completion_makes_a_new_one(
    agg: AggregatorService,
) -> None:
    task = await agg.add_item(title="Backup", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "weekly")
    await agg.mark_done(task.id)
    await agg.mark_undone(task.id)
    assert [r["id"] for r in await _open_tasks(agg, "Backup")] == [str(task.id)]
    await agg.mark_done(task.id)
    assert len(await _open_tasks(agg, "Backup")) == 1


async def test_s05_a_follow_up_already_completed_is_not_taken_back(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Journal", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "daily")
    await agg.mark_done(task.id)
    (follow_up,) = await _open_tasks(agg, "Journal")
    await agg.mark_done(follow_up["id"])  # type: ignore[arg-type]
    await agg.mark_undone(task.id)
    still = await agg.cache.get_item_row(str(follow_up["id"]))
    assert still is not None and bool(still["done"]) and not bool(still["archived"])


async def test_s06_stopping_the_repeat_means_completion_creates_nothing(
    agg: AggregatorService,
) -> None:
    task = await agg.add_item(title="One-off", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "daily")
    assert await recurrence.set_recurrence(agg, str(task.id), None) == {"repeat": None}
    await agg.mark_done(task.id)
    assert await _open_tasks(agg, "One-off") == []


async def test_s07_notes_and_unreadable_rules_are_refused(agg: AggregatorService) -> None:
    note = await agg.add_item(title="Idea", is_task=False)
    with pytest.raises(ValidationError):
        await recurrence.set_recurrence(agg, str(note.id), "daily")
    task = await agg.add_item(title="Task", is_task=True)
    with pytest.raises(ValidationError):
        await recurrence.set_recurrence(agg, str(task.id), "whenever")
    assert await agg.cache.get_recurrences() == {}


async def test_s08_the_rule_is_stored_by_key(agg: AggregatorService) -> None:
    task = await agg.add_item(title="Gym", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "every weekday")
    assert await agg.cache.get_recurrences() == {str(task.id): "weekdays:1"}


async def _aggregator_in(zone: str, now: datetime) -> AggregatorService:
    from notesmcp.aggregator.registry import build_sources
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

    cache = UnifiedCache(path=":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings(timezone=zone)
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store, clock=lambda: now
    )


@pytest.mark.parametrize(
    ("rule", "expected"),
    [("weekly", "Fri 06 Nov 00:00"), ("every weekday", "Mon 02 Nov 00:00")],
)
async def test_a_follow_up_keeps_the_local_day_across_the_clock_change(
    rule: str, expected: str
) -> None:
    from zoneinfo import ZoneInfo

    new_york = ZoneInfo("America/New_York")
    due = datetime(2026, 10, 30, 0, tzinfo=new_york).astimezone(UTC)  # Friday, local midnight
    agg = await _aggregator_in("America/New_York", datetime(2026, 10, 30, 14, tzinfo=UTC))
    task = await agg.add_item(title="Weekly report", is_task=True, due_at=due)
    await recurrence.set_recurrence(agg, str(task.id), rule)
    await agg.mark_done(task.id)
    (follow_up,) = await _open_tasks(agg, "Weekly report")
    shown = datetime.fromisoformat(str(follow_up["due_at"])).astimezone(new_york)
    assert shown.strftime("%a %d %b %H:%M") == expected


async def test_a_follow_up_that_fails_does_not_fail_the_completion_and_a_retry_creates_it(
    agg: AggregatorService,
) -> None:
    task = await agg.add_item(title="Water plants", is_task=True)
    await agg.cache.set_recurrence(str(task.id), "not a rule")
    done = await agg.mark_done(task.id)
    assert done.done is True, "the completion stands even though the follow-up failed"
    assert await _open_tasks(agg, "Water plants") == []

    await agg.cache.set_recurrence(str(task.id), "days:1")
    again = await agg.mark_done(task.id)
    assert again.done is True
    (follow_up,) = await _open_tasks(agg, "Water plants")
    assert await agg.cache.get_spawn(str(task.id)) == str(follow_up["id"])


async def test_the_follow_up_is_created_even_when_agents_may_not_create_items(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.aggregator import item_writes

    task = await agg.add_item(title="Stand-up", is_task=True)
    await recurrence.set_recurrence(agg, str(task.id), "daily")

    async def refuse(*_args: object, **kwargs: object) -> None:
        if _args[1:2] == ("add_item",):
            raise ValidationError(field="rule", reason="held")

    monkeypatch.setattr(item_writes, "guard", refuse)
    await agg.mark_done(task.id)
    assert len(await _open_tasks(agg, "Stand-up")) == 1
