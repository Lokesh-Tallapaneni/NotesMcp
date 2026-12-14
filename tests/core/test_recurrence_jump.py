"""next_due jumps close to the target but lands where stepping one period at a time would."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from notesmcp.core import recurrence
from notesmcp.core.errors import ValidationError
from notesmcp.core.recurrence import Rule, next_due, parse_rule
from tests.databases import SQLITE_UPGRADE, make_cache


def _stepped(rule: Rule, due: datetime, after: datetime, zone: ZoneInfo) -> datetime:
    wall = due.astimezone(zone).replace(tzinfo=None)
    step = 0
    while True:
        step += 1
        if rule.unit == "days":
            nxt = wall + timedelta(days=rule.interval * step)
        elif rule.unit == "weeks":
            nxt = wall + timedelta(weeks=rule.interval * step)
        elif rule.unit == "months":
            nxt = recurrence._add_months(wall, rule.interval * step)
        elif rule.unit == "years":
            nxt = recurrence._add_months(wall, 12 * rule.interval * step)
        else:
            nxt = wall + timedelta(days=step)
            while nxt.weekday() >= 5:
                nxt += timedelta(days=1)
        instant = nxt.replace(tzinfo=zone).astimezone(UTC)
        if instant > after:
            return instant


RULES = [
    Rule(1, "days"),
    Rule(3, "days"),
    Rule(1, "weeks"),
    Rule(2, "weeks"),
    Rule(1, "months"),
    Rule(5, "months"),
    Rule(1, "years"),
    Rule(1, "weekdays"),
]
ZONES = [ZoneInfo("UTC"), ZoneInfo("America/New_York"), ZoneInfo("Asia/Kolkata")]
AFTER = datetime(2026, 11, 3, 6, 30, tzinfo=UTC)
DUES = [
    datetime(2026, 1, 31, 9, 0, tzinfo=UTC),
    datetime(2024, 2, 29, 23, 30, tzinfo=UTC),
    datetime(2026, 3, 8, 7, 0, tzinfo=UTC),
    datetime(2026, 11, 1, 5, 59, tzinfo=UTC),
    datetime(2026, 11, 3, 6, 30, tzinfo=UTC),
    datetime(2026, 11, 2, 6, 31, tzinfo=UTC),
    datetime(2019, 8, 31, 12, 0, tzinfo=UTC),
    datetime(2027, 1, 1, tzinfo=UTC),
]


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.key())
@pytest.mark.parametrize("zone", ZONES, ids=str)
def test_the_jump_lands_where_stepping_does(rule: Rule, zone: ZoneInfo) -> None:
    for due in DUES:
        for shift in range(0, 24 * 40, 7):
            after = AFTER + timedelta(hours=shift)
            assert next_due(rule, due, after=after, zone=zone) == _stepped(
                rule, due, after, zone
            ), (
                due,
                after,
            )


def test_a_due_date_far_back_is_quick() -> None:
    started = time.perf_counter()
    next_due(Rule(1, "days"), datetime(1, 1, 1, tzinfo=UTC), after=AFTER)
    assert time.perf_counter() - started < 0.05


def test_weekdays_takes_no_interval() -> None:
    assert parse_rule("weekdays:1") == Rule(1, "weekdays")
    with pytest.raises(ValidationError, match="no interval"):
        parse_rule("weekdays:5")


@SQLITE_UPGRADE
async def test_a_stored_weekdays_interval_is_rewritten_by_the_migration(tmp_path: Path) -> None:

    cache = make_cache(str(tmp_path / "c.db"))
    await cache.open()
    await cache.migrate()
    conn = cache._require_conn()
    await conn.execute("INSERT INTO item_recurrence VALUES ('a', 'weekdays:5', 'x')")
    # Later migrations go too: the runner refuses to apply one below the highest applied.
    await conn.execute("DELETE FROM _schema_version WHERE version >= 41")
    await cache.migrate()
    rows = await (await conn.execute("SELECT rule FROM item_recurrence")).fetchall()
    assert [r[0] for r in rows] == ["weekdays:1"]
    await cache.close()
