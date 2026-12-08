"""The scale seed writes change history the way the change log does: past times and ISO dates."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import UTC, date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import seed_scale

DATE_FIELDS = ("due_at", "snoozed_until")


async def test_a_seed_made_any_time_on_its_day_has_no_future_change_and_only_real_dates(
    tmp_path: Path,
) -> None:
    db = tmp_path / "notes.db"
    anchor = date(2026, 12, 8)
    await seed_scale.seed(db, seed_scale.PROFILES["small"], 20261126, anchor)
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT at, diff FROM item_changes").fetchall()
    assert rows
    # Even run at the first moment of the anchor day, nothing it wrote may lie after it.
    day_start = datetime(anchor.year, anchor.month, anchor.day, tzinfo=UTC)
    assert max(datetime.fromisoformat(at) for at, _ in rows) <= day_start
    values = [
        value
        for _, diff in rows
        if diff is not None
        for field, pair in json.loads(diff).items()
        if field in DATE_FIELDS
        for value in pair
        if value is not None
    ]
    assert values and all(isinstance(datetime.fromisoformat(value), datetime) for value in values)
