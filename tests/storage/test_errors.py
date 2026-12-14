"""A driver reports constraint and lock failures as ``core/errors`` types, in a block or not."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, nullcontext

import pytest

from notesmcp.core.errors import ConflictError, NotesMCPError, ValidationError
from notesmcp.storage.contract import Database


@pytest.fixture
async def db(database: Database) -> AsyncIterator[Database]:
    await database.execute("CREATE TABLE parent (id TEXT PRIMARY KEY)")
    await database.execute(
        "CREATE TABLE child (id TEXT PRIMARY KEY, parent_id TEXT NOT NULL "
        "REFERENCES parent(id), n INTEGER CHECK (n > 0))"
    )
    await database.execute("INSERT INTO parent (id) VALUES ('p')")
    await database.execute("INSERT INTO child (id, parent_id, n) VALUES ('c', 'p', 1)")
    yield database


def _scope(db: Database, in_block: bool) -> AbstractAsyncContextManager[object]:
    return db.transaction() if in_block else nullcontext()


@pytest.mark.parametrize("in_block", [False, True])
@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("INSERT INTO child (id, parent_id, n) VALUES ('c', 'p', 2)", ConflictError),
        ("INSERT INTO child (id, parent_id, n) VALUES ('d', 'nobody', 2)", ValidationError),
        ("INSERT INTO child (id, parent_id, n) VALUES ('d', 'p', 0)", ValidationError),
        ("INSERT INTO child (id, parent_id, n) VALUES ('d', NULL, 2)", ValidationError),
    ],
    ids=["unique", "foreign-key", "check", "not-null"],
)
async def test_a_constraint_failure_is_a_typed_error(
    db: Database, sql: str, expected: type[NotesMCPError], in_block: bool
) -> None:
    with pytest.raises(expected):
        async with _scope(db, in_block):
            await db.execute(sql)
    assert [r["id"] for r in await db.fetch_all("SELECT id FROM child")] == ["c"]


async def test_a_missing_table_is_an_adapter_error(db: Database) -> None:
    from notesmcp.core.errors import AdapterError

    with pytest.raises(AdapterError, match="no_such_table"):
        await db.fetch_all("SELECT * FROM no_such_table")
