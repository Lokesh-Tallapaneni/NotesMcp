"""The cache a test runs on: SQLite unless NOTESMCP_TEST_DATABASE=postgres.

On a Postgres run every ``make_cache`` path gets a database of its own on the session's test
server, so a test that opens the same path twice (a restart) sees its own rows again, and no two
tests share one. ``:memory:`` is a new database each time, as it is on SQLite. Each is a copy of one
migrated database, made once per test process: running every migration again took most of the run.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.storage.contract import Backend

TEST_DATABASE = os.environ.get("NOTESMCP_TEST_DATABASE", "sqlite")
ON_POSTGRES = TEST_DATABASE == "postgres"

# Why a test runs on SQLite only (skipped when NOTESMCP_TEST_DATABASE=postgres).
SQLITE_QUERY_PLAN = pytest.mark.sqlite_only(reason="reads SQLite's query plan")
SQLITE_STATEMENT_COUNT = pytest.mark.sqlite_only(
    reason="counts statements through SQLite's own connection; the SQL is the same on Postgres"
)
SQLITE_UPGRADE = pytest.mark.sqlite_only(
    reason="upgrades a database made by an older SQLite schema; Postgres starts at the baseline"
)
SQLITE_CATALOG = pytest.mark.sqlite_only(
    reason="reads SQLite's catalog; the schema parity test checks Postgres has the same schema"
)
SQLITE_FILE_LOCK = pytest.mark.sqlite_only(
    reason="holds SQLite's file lock from a second connection"
)
SQLITE_FILE_READ = pytest.mark.sqlite_only(
    reason="reads the SQLite file from a plain sqlite3 connection; the code is the same on Postgres"
)
SQLITE_PRAGMA = pytest.mark.sqlite_only(
    reason="checks a SQLite PRAGMA (journal mode, foreign keys)"
)
SQLITE_FILE = pytest.mark.sqlite_only(
    reason="checks the SQLite file at sqlite_path; a Postgres database has no file"
)
SQLITE_DEFAULT = pytest.mark.sqlite_only(
    reason="checks what an unset NOTESMCP_DATABASE_URL means; each Postgres test has its own"
)
SQLITE_FILE_BACKUP = pytest.mark.sqlite_only(
    reason="copies the SQLite file; a Postgres host keeps its own backups (pg_dump, snapshots)"
)

# Set once per test process by the session fixture in tests/conftest.py.
_postgres_admin_url: str | None = None
# The migrated database ``make_cache`` copies; it stays until the server goes.
_template: str | None = None
# This test's databases: by make_cache path, and every one created (dropped when it ends).
_databases_by_path: dict[str, str] = {}
_created: list[str] = []


def use_postgres_server(admin_url: str) -> None:
    """Point ``make_cache`` at the session's Postgres server (``postgresql://.../postgres``)."""
    global _postgres_admin_url
    _postgres_admin_url = admin_url


def make_cache(path: str | Path = ":memory:", **kw: Any) -> UnifiedCache:
    """A cache (not opened yet) on ``path``; the same ``path`` in one test is the same database."""
    if not ON_POSTGRES:
        return UnifiedCache(path=str(path), **kw)
    return make_postgres_cache(postgres_database_for(path), **kw)


def postgres_database_for(path: str | Path) -> str:
    """The Postgres database that stands for the SQLite file ``path`` in this test."""
    key = str(Path(path)) if str(path) != ":memory:" else ":memory:"
    dsn = _databases_by_path.get(key) if key != ":memory:" else None
    if dsn is None:
        dsn = create_test_database(template=_migrated_template())
        if key != ":memory:":
            _databases_by_path[key] = dsn
    return dsn


def make_sqlite_cache(path: str | Path, **kw: Any) -> UnifiedCache:
    """A cache (not opened yet) on the SQLite file ``path``, whatever the suite runs on."""
    return UnifiedCache(path=str(path), **kw)


def make_postgres_cache(dsn: str, **kw: Any) -> UnifiedCache:
    """A cache (not opened yet) on the Postgres database ``dsn``."""
    from notesmcp.storage.postgres.driver import PostgresDatabase

    return UnifiedCache(database=PostgresDatabase(dsn), **kw)


def _database_name() -> str:
    return f"t_{uuid.uuid4().hex[:16]}"


def _migrated_template() -> str:
    """The name of the database every ``make_cache`` database starts as a copy of."""
    global _template
    if _template is None:
        dsn = create_test_database()

        async def migrate() -> None:
            cache = make_postgres_cache(dsn)
            await cache.open()
            await cache.migrate()
            await cache.close()

        # The caller may already run an event loop, so this one gets a thread of its own.
        with ThreadPoolExecutor(max_workers=1) as thread:
            thread.submit(asyncio.run, migrate()).result()
        name = dsn.rsplit("/", 1)[1]
        _created.remove(name)
        _template = name
    return _template


def drop_template() -> None:
    """Drop the migrated database, so a hosted test server keeps nothing."""
    global _template
    if _template is not None:
        _created.append(_template)
        _template = None
        drop_test_databases()


def create_test_database(template: str | None = None) -> str:
    """A new database on the session's server, dropped when the test ends: empty, or a copy."""
    import psycopg

    if _postgres_admin_url is None:
        raise RuntimeError("NOTESMCP_TEST_DATABASE=postgres but no test server was started")
    name = _database_name()
    with psycopg.connect(_postgres_admin_url, autocommit=True) as conn:
        copied = f' TEMPLATE "{template}"' if template else ""
        conn.execute(f'CREATE DATABASE "{name}"{copied}')
    _created.append(name)
    return _postgres_admin_url.rsplit("/", 1)[0] + f"/{name}"


def forget_test_paths() -> None:
    """The next test's ``make_cache`` paths name new databases (the old ones live until dropped)."""
    _databases_by_path.clear()


def drop_test_databases() -> None:
    """Drop the databases created so far, ending any connection a leftover cache still holds."""
    import psycopg

    names, _created[:] = list(_created), []
    _databases_by_path.clear()
    if not names or _postgres_admin_url is None:
        return
    with psycopg.connect(_postgres_admin_url, autocommit=True) as conn:
        for name in names:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def assert_connections_closed(connections: list[Any]) -> None:
    """Each driver connection is closed: an aiosqlite thread has ended, a psycopg one is closed."""
    for conn in connections:
        thread = getattr(conn, "_thread", None)
        if thread is None:
            assert conn.closed
            continue
        thread.join(timeout=5)
        assert not thread.is_alive()


async def add_trigger(
    cache: UnifiedCache,
    *,
    name: str,
    on: str,
    table: str,
    run: str | None = None,
    fail: str | None = None,
    condition: str | None = None,
) -> None:
    """A row trigger ``on`` ("AFTER INSERT", ...) that runs one statement or fails with ``fail``.

    Written in the dialect of the cache's database, so a test can inject a write or a failure
    on SQLite and Postgres alike. ``condition`` reads the row as NEW.
    """
    db = cache._db
    if db.backend is Backend.POSTGRES:
        action = f"RAISE EXCEPTION '{fail}'" if fail else run
        if condition:
            action = f"IF {condition} THEN {action}; END IF"
        await db.execute(
            f"CREATE FUNCTION {name}_fn() RETURNS trigger LANGUAGE plpgsql AS $body$ "
            f"BEGIN {action}; RETURN COALESCE(NEW, OLD); END $body$"
        )
        await db.execute(
            f"CREATE TRIGGER {name} {on} ON {table} FOR EACH ROW EXECUTE FUNCTION {name}_fn()"
        )
        return
    action = f"SELECT RAISE(ABORT, '{fail}')" if fail else run
    when = f" WHEN {condition}" if condition else ""
    await db.execute(f"CREATE TRIGGER {name} {on} ON {table}{when} BEGIN {action}; END")


async def fresh_postgres_dsn(container: Any) -> str:
    """A new, empty database on the test Postgres server, so tests never see each other's rows."""
    import psycopg

    admin = container.get_connection_url(driver=None)
    name = _database_name()
    async with await psycopg.AsyncConnection.connect(admin, autocommit=True) as conn:
        await conn.execute(f'CREATE DATABASE "{name}"')
    return admin.rsplit("/", 1)[0] + f"/{name}"


__all__ = [
    "ON_POSTGRES",
    "SQLITE_CATALOG",
    "SQLITE_DEFAULT",
    "SQLITE_FILE",
    "SQLITE_FILE_BACKUP",
    "SQLITE_FILE_LOCK",
    "SQLITE_FILE_READ",
    "SQLITE_PRAGMA",
    "SQLITE_QUERY_PLAN",
    "SQLITE_STATEMENT_COUNT",
    "SQLITE_UPGRADE",
    "add_trigger",
    "assert_connections_closed",
    "create_test_database",
    "drop_template",
    "drop_test_databases",
    "forget_test_paths",
    "fresh_postgres_dsn",
    "make_cache",
    "make_postgres_cache",
    "make_sqlite_cache",
    "postgres_database_for",
    "use_postgres_server",
]
