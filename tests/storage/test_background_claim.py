"""One process per SQLite database runs the timed syncs and the jobs (ARCH-003)."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.storage.postgres.driver import PostgresDatabase
from notesmcp.storage.sqlite.driver import SqliteDatabase

pytestmark = pytest.mark.sqlite_only(reason="the claim is a lock file beside the SQLite file")


async def test_one_database_object_holds_the_background_work_until_it_closes(
    tmp_path: Path,
) -> None:
    first = SqliteDatabase(tmp_path / "notes.db")
    second = SqliteDatabase(tmp_path / "notes.db")
    await first.open()
    await second.open()
    try:
        assert first.claim_background_work()
        assert first.claim_background_work()  # asked every tick: still this one
        assert not second.claim_background_work()
        await first.close()
        assert second.claim_background_work()
    finally:
        await first.close()
        await second.close()


async def test_a_database_in_memory_is_never_shared(tmp_path: Path) -> None:
    db = SqliteDatabase(Path(":memory:"))
    await db.open()
    try:
        assert db.claim_background_work()
    finally:
        await db.close()


def test_postgres_already_keeps_every_other_server_off() -> None:
    assert PostgresDatabase("postgresql://unused/db").claim_background_work()
