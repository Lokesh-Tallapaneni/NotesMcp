"""NotesMCP keeps its tables in its own schema, out of reach of a host's public API roles.

Supabase serves the ``public`` schema over its Data API and grants its ``anon`` role (whose key
is public) every right on each table created there, so tables in ``public`` would hand the stored
credentials and every item to anyone holding that key.
"""

from __future__ import annotations

from typing import Any

import psycopg

from tests.databases import fresh_postgres_dsn, make_postgres_cache

_SUPABASE_DEFAULTS = (
    "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') "
    "THEN CREATE ROLE anon NOLOGIN; END IF; END $$",
    "GRANT USAGE ON SCHEMA public TO anon",
    "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon",
)


async def test_tables_live_in_the_notesmcp_schema_where_a_public_api_role_cannot_reach_them(
    postgres_container: Any,
) -> None:
    dsn = await fresh_postgres_dsn(postgres_container)
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        for statement in _SUPABASE_DEFAULTS:
            await conn.execute(statement)

    cache = make_postgres_cache(dsn)
    await cache.open()
    try:
        await cache.migrate()
    finally:
        await cache.close()

    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        cur = await conn.execute(
            "SELECT table_schema, count(*) FROM information_schema.tables "
            "WHERE table_schema IN ('public', 'notesmcp') GROUP BY table_schema"
        )
        by_schema = dict(await cur.fetchall())
        cur = await conn.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname IN ('public', 'notesmcp') AND c.relkind = 'r' "
            "AND (has_table_privilege('anon', c.oid, 'SELECT') "
            "OR has_table_privilege('anon', c.oid, 'INSERT'))"
        )
        reachable = [r[0] for r in await cur.fetchall()]

    assert by_schema.get("notesmcp", 0) > 10 and "public" not in by_schema, by_schema
    assert reachable == [], f"anon can read or write: {reachable}"
