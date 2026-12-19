"""A Postgres migration runs without the connection's statement time limit, and only it does."""

from __future__ import annotations

from typing import Any

from notesmcp.storage.postgres.driver import PostgresDatabase
from tests.databases import fresh_postgres_dsn


async def test_a_migration_has_no_statement_limit_and_the_limit_returns_after(
    postgres_container: Any,
) -> None:
    db = PostgresDatabase(await fresh_postgres_dsn(postgres_container))
    await db.open()
    try:
        async with db.migration_block(rebuild=False) as tx:
            assert (await tx.fetch_one("SHOW statement_timeout"))[0] == "0"  # type: ignore[index]
        async with db.transaction() as tx:
            assert (await tx.fetch_one("SHOW statement_timeout"))[0] == "30s"  # type: ignore[index]
    finally:
        await db.close()
