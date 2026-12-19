"""A streamed Postgres read arrives a page at a time through a server-side cursor (PERF-008)."""

from __future__ import annotations

from typing import Any

from notesmcp.storage.postgres.driver import PostgresDatabase
from tests.databases import fresh_postgres_dsn

_ROWS = "SELECT g FROM generate_series(1, 1200) AS g ORDER BY g"


async def test_a_stream_inside_a_block_reads_through_a_server_cursor(
    postgres_container: Any,
) -> None:
    db = PostgresDatabase(await fresh_postgres_dsn(postgres_container))
    await db.open()
    try:
        seen: list[int] = []
        cursors: list[str] = []
        async with db.transaction() as tx:
            async for row in tx.stream(_ROWS):
                if not cursors:
                    cursors = [r[0] for r in await tx.fetch_all("SELECT name FROM pg_cursors")]
                seen.append(row[0])
        assert seen == list(range(1, 1201))
        assert any(name.startswith("notesmcp_stream_") for name in cursors)
    finally:
        await db.close()


async def test_a_stream_outside_a_block_reads_every_row_and_leaves_no_transaction(
    postgres_container: Any,
) -> None:
    db = PostgresDatabase(await fresh_postgres_dsn(postgres_container))
    await db.open()
    try:
        assert [row[0] async for row in db.stream(_ROWS)] == list(range(1, 1201))
        assert (await db.fetch_one("SELECT 1")) is not None
    finally:
        await db.close()
