"""Reading which agents a database knows, without opening it for the server."""

from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from notesmcp.storage import agent_ids
from notesmcp.storage.agent_ids import read_agent_ids
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import DatabaseUrl
from tests.databases import fresh_postgres_dsn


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


async def test_a_postgres_database_is_asked_and_a_lock_does_not_hold_up_the_caller(
    postgres_container: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    import psycopg

    dsn = await fresh_postgres_dsn(postgres_container)
    url = DatabaseUrl(backend=Backend.POSTGRES, dsn=dsn, host="127.0.0.1", dbname="notes")
    monkeypatch.setattr(agent_ids, "_CONNECT_S", 1)
    with psycopg.connect(dsn) as other:
        # Where the server keeps its tables; the same name in ``public`` is somebody else's.
        other.execute("CREATE SCHEMA IF NOT EXISTS notesmcp")
        other.execute("CREATE TABLE notesmcp.managed_agents (id TEXT PRIMARY KEY)")
        other.execute("INSERT INTO notesmcp.managed_agents VALUES ('a1')")
        other.execute("CREATE TABLE public.managed_agents (id TEXT PRIMARY KEY)")
        other.commit()
        assert read_agent_ids(url) == frozenset({"a1"})
        other.execute("LOCK TABLE notesmcp.managed_agents IN ACCESS EXCLUSIVE MODE")
        started = time.monotonic()
        assert read_agent_ids(url) is None
        assert time.monotonic() - started < 10
