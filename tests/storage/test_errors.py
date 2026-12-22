"""A driver reports constraint and lock failures as ``core/errors`` types, in a block or not."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, nullcontext

import pytest

from notesmcp.core.errors import AdapterError, ConflictError, NotesMCPError, ValidationError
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


_ANSWERS = {
    "unique": "This would duplicate something that already exists.",
    "foreign-key": "reference: names something that does not exist",
    "check": "value: is not an allowed value",
    "not-null": "parent_id: is required",
}
_FAILING = {
    "unique": "INSERT INTO child (id, parent_id, n) VALUES ('c', 'p', 2)",
    "foreign-key": "INSERT INTO child (id, parent_id, n) VALUES ('d', 'nobody', 2)",
    "check": "INSERT INTO child (id, parent_id, n) VALUES ('d', 'p', 0)",
    "not-null": "INSERT INTO child (id, parent_id, n) VALUES ('d', NULL, 2)",
}


@pytest.mark.parametrize("kind", list(_FAILING))
async def test_a_refusal_reads_the_same_on_every_backend_and_names_no_table(
    db: Database, kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="notesmcp.storage.errors")
    with pytest.raises(NotesMCPError) as caught:
        await db.execute(_FAILING[kind])
    assert str(caught.value) == _ANSWERS[kind]
    assert "child" not in str(caught.value) and "constraint" not in str(caught.value)
    # The database's own words stay on the server.
    assert any(getattr(r, "detail", "") for r in caplog.records)


async def test_a_missing_table_is_a_store_failure_that_keeps_its_words_off_the_wire(
    db: Database, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(AdapterError) as caught:
        await db.fetch_all("SELECT * FROM no_such_table")
    assert str(caught.value).endswith("The database could not complete this request.")
    assert "no_such_table" not in str(caught.value)
    assert "no_such_table" not in str(caught.value.details())
    assert "no_such_table" in (caught.value.driver_detail or "")
    assert any("no_such_table" in getattr(r, "detail", "") for r in caplog.records)
