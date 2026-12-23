"""Summary labels: ISO calendar weeks, and one bad stored timestamp never fails the query."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.fence import Fence
from notesmcp.storage.sqlite.functions import _local_strftime
from tests.databases import make_cache

_DAY_START = datetime(2026, 12, 5, tzinfo=UTC)


@pytest.fixture
async def cache(tmp_path: Path):  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "a.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _set(cache: UnifiedCache, item_id: str, column: str, value: str) -> None:
    async with cache.connect() as conn:
        await conn.execute(f"UPDATE items SET {column} = ? WHERE id = ?", (value, item_id))


def test_a_malformed_timestamp_formats_as_null() -> None:
    assert _local_strftime("not a date", "%Y-%m", "UTC") is None


async def test_a_malformed_due_date_does_not_fail_the_summary(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="good", source="local", external_id=None, title="g", is_task=True)
    await cache.upsert_item(id="bad", source="local", external_id=None, title="b", is_task=True)
    await _set(cache, "good", "due_at", "2026-11-18T09:00:00+00:00")
    await _set(cache, "bad", "due_at", "next tuesday")
    rows = await cache.count_grouped(["due_week"], day_start=_DAY_START, zone="UTC")
    assert {r["group"][0]: r["count"] for r in rows} == {"2026-W47": 1, "No due date": 1}


@pytest.mark.parametrize(
    ("due", "label"),
    [
        ("2026-01-01T12:00:00+00:00", "2026-W01"),
        ("2027-01-01T12:00:00+00:00", "2026-W53"),
        ("2027-01-04T12:00:00+00:00", "2027-W01"),
    ],
)
async def test_weeks_are_iso_weeks_with_no_week_zero(
    cache: UnifiedCache, due: str, label: str
) -> None:
    await cache.upsert_item(id="t", source="local", external_id=None, title="t", is_task=True)
    await _set(cache, "t", "due_at", due)
    await _set(cache, "t", "done_at", due)
    for dimension in ("due_week", "done_week"):
        rows = await cache.count_grouped([dimension], day_start=_DAY_START, zone="UTC")
        assert [r["group"][0] for r in rows] == [label]


async def test_a_fenced_count_keeps_an_item_whose_snooze_has_ended(cache: UnifiedCache) -> None:
    """The fence and the snooze clause each bind their own value: the snooze is compared with
    now, never with the fence's project id."""
    await cache.upsert_project(id="pa", source="local", external_id=None, name="A")
    for item_id in ("woke", "plain"):
        await cache.upsert_item(
            id=item_id, source="local", external_id=None, title=item_id, project_id="pa"
        )
    await _set(cache, "woke", "snoozed_until", "2026-01-01T00:00:00+00:00")
    fence = Fence(roots=(("pa", "write"),), read=frozenset({"pa"}), write=frozenset({"pa"}))
    fenced = cache.get_fenced_copy(fence)
    rows = await fenced.count_grouped(["project"], day_start=_DAY_START, zone="UTC")
    unfenced = await cache.count_grouped(["project"], day_start=_DAY_START, zone="UTC")
    assert [(r["group"], r["count"]) for r in rows] == [(["A"], 2)]
    assert rows == unfenced


async def test_an_impossible_due_date_does_not_fail_the_summary(cache: UnifiedCache) -> None:
    """Old data may hold "2026-02-31"; Postgres' cast in local_strftime refused the whole
    Insights summary over it, where SQLite reads it as no date."""
    await cache.upsert_item(id="odd", source="local", external_id=None, title="o", is_task=True)
    await _set(cache, "odd", "due_at", "2026-02-31T10:00:00+00:00")
    rows = await cache.count_grouped(["due_week"], day_start=_DAY_START, zone="UTC")
    assert [(r["group"], r["count"]) for r in rows] == [(["No due date"], 1)]
