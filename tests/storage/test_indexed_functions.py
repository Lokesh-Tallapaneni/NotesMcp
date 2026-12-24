"""julianday() is in Postgres indexes, so a change to it ships a migration that rebuilds them.

functions.sql is installed with CREATE OR REPLACE on every open, not as a migration: a changed
body would leave the old answers in idx_items_snoozed, idx_items_task_due_order and
idx_items_due_instant, and the filters over them would silently pick the wrong rows.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

FUNCTIONS = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "storage" / "postgres"
_JULIANDAY = re.compile(r"CREATE OR REPLACE FUNCTION julianday\(.*?\$\$;", re.DOTALL)
# The definition as migration 0084 last rebuilt its indexes for. To change julianday, add a
# migration that REINDEXes every index over it (as 0084 does), then put the new value here.
REINDEXED_FOR = "7e0332d54e1ac709"


def _fingerprint() -> str:
    match = _JULIANDAY.search((FUNCTIONS / "functions.sql").read_text(encoding="utf-8"))
    assert match, "julianday is no longer defined in functions.sql"
    return hashlib.sha256(" ".join(match.group(0).split()).encode()).hexdigest()[:16]


def test_julianday_has_not_changed_since_its_indexes_were_rebuilt() -> None:
    assert _fingerprint() == REINDEXED_FOR, (
        "julianday changed: ship a Postgres migration that REINDEXes idx_items_snoozed, "
        "idx_items_task_due_order and idx_items_due_instant, then update REINDEXED_FOR"
    )


def test_the_last_rebuild_is_a_migration() -> None:
    rebuilt = (FUNCTIONS / "migrations" / "0084_index_repairs.sql").read_text(encoding="utf-8")
    for index in ("idx_items_snoozed", "idx_items_task_due_order", "idx_items_due_instant"):
        assert f"REINDEX INDEX {index};" in rebuilt
