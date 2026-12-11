"""Item and project times are stored in UTC, so text comparison and ordering match real time."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from notesmcp.cache.unified import _MIGRATIONS_DIR, UnifiedCache
from tests.databases import make_cache

IST = timezone(timedelta(hours=5, minutes=30))
PST = timezone(timedelta(hours=-8))
MIGRATION = _MIGRATIONS_DIR / "0039_utc_item_and_project_times.sql"


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _row(cache: UnifiedCache, table: str, row_id: str) -> dict[str, object]:
    async with cache._require_conn().execute(
        f"SELECT * FROM {table} WHERE id = ?", (row_id,)
    ) as cur:
        return dict(await cur.fetchone())  # type: ignore[arg-type]


async def test_an_offset_time_is_stored_as_utc(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="I1",
        source="local",
        external_id=None,
        title="t",
        done=True,
        done_at=datetime(2026, 12, 5, 1, 0, tzinfo=PST),
        created_at=datetime(2026, 12, 5, 10, 0, tzinfo=IST),
        updated_at=datetime(2026, 12, 5, 10, 0, 0, 250000, tzinfo=IST),
    )
    row = await _row(cache, "items", "I1")
    assert row["created_at"] == "2026-12-05T04:30:00+00:00"
    assert row["updated_at"] == "2026-12-05T04:30:00.250000+00:00"
    assert row["done_at"] == "2026-12-05T09:00:00+00:00"


async def test_updated_before_finds_an_item_written_with_an_offset(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="I1",
        source="local",
        external_id=None,
        title="t",
        updated_at=datetime(2026, 12, 5, 10, 0, tzinfo=IST),
    )
    found = await cache.find_item_rows(updated_before=datetime(2026, 12, 5, 4, 45, tzinfo=UTC))
    assert [r["id"] for r in found] == ["I1"]


async def test_a_project_time_is_stored_as_utc(cache: UnifiedCache) -> None:
    await cache.upsert_project(
        id="P1",
        source="local",
        external_id=None,
        name="p",
        created_at=datetime(2026, 12, 5, 10, 0, tzinfo=IST),
        updated_at=datetime(2026, 12, 5, 10, 0, tzinfo=IST),
    )
    row = await _row(cache, "projects", "P1")
    assert row["created_at"] == row["updated_at"] == "2026-12-05T04:30:00+00:00"


@pytest.mark.parametrize("field", ["created_at", "updated_at", "done_at"])
async def test_a_naive_time_is_refused(cache: UnifiedCache, field: str) -> None:
    with pytest.raises(ValueError, match="naive"):
        await cache.upsert_item(
            id="I1",
            source="local",
            external_id=None,
            title="t",
            **{field: datetime(2026, 12, 5, 10, 0)},  # type: ignore[arg-type]
        )


@pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
async def test_the_migration_rewrites_stored_offsets_to_utc(cache: UnifiedCache) -> None:
    await cache.upsert_item(id="I1", source="local", external_id=None, title="a")
    await cache.upsert_item(id="I2", source="local", external_id=None, title="b")
    await cache.upsert_project(id="P1", source="local", external_id=None, name="p")
    conn = cache._require_conn()
    old = {
        "I1": ("2026-12-05T10:00:00+05:30", "2026-12-05T10:00:00.123456+05:30", None),
        "I2": ("2026-12-05T05:00:00", "2026-12-04T23:00:00-08:00", "2026-12-05T07:00:00Z"),
    }
    for item_id, (created, updated, done) in old.items():
        await conn.execute(
            "UPDATE items SET created_at = ?, updated_at = ?, done_at = ? WHERE id = ?",
            (created, updated, done, item_id),
        )
    await conn.execute(
        "UPDATE projects SET created_at = ?, updated_at = ? WHERE id = 'P1'",
        ("2026-12-05T10:00:00+05:30", "2026-12-05T04:30:00+00:00"),
    )
    await conn.executescript(MIGRATION.read_text(encoding="utf-8"))
    i1, i2 = await _row(cache, "items", "I1"), await _row(cache, "items", "I2")
    assert (i1["created_at"], i1["updated_at"], i1["done_at"]) == (
        "2026-12-05T04:30:00+00:00",
        "2026-12-05T04:30:00.123456+00:00",
        None,
    )
    assert (i2["created_at"], i2["updated_at"], i2["done_at"]) == (
        "2026-12-05T05:00:00+00:00",
        "2026-12-05T07:00:00+00:00",
        "2026-12-05T07:00:00+00:00",
    )
    p1 = await _row(cache, "projects", "P1")
    assert p1["created_at"] == p1["updated_at"] == "2026-12-05T04:30:00+00:00"
