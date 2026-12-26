"""Reading which agents a database knows, without opening it for the server."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from notesmcp.storage.agent_ids import read_agent_ids
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import DatabaseUrl


def test_a_database_without_agents_is_not_one_that_cannot_say(tmp_path: Path) -> None:
    path = tmp_path / "notes.db"
    url = DatabaseUrl(backend=Backend.SQLITE, path=path)
    assert read_agent_ids(url) is None and not path.exists()
    with closing(sqlite3.connect(path)) as db:
        assert read_agent_ids(url) is None  # no such table
        db.execute("CREATE TABLE managed_agents (id TEXT PRIMARY KEY)")
        db.commit()
        assert read_agent_ids(url) == frozenset()


def test_a_postgres_server_that_does_not_answer_says_nothing_of_its_password(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dsn = "postgresql://me:hunter2@127.0.0.1:1/notes"
    url = DatabaseUrl(backend=Backend.POSTGRES, dsn=dsn, host="127.0.0.1", dbname="notes")
    assert read_agent_ids(url) is None
    assert caplog.records and "hunter2" not in caplog.text
