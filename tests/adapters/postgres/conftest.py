import uuid
from collections.abc import AsyncIterator

import psycopg
import pytest_asyncio

from notesmcp.adapters.postgres.adapter import PostgresAdapter


@pytest_asyncio.fixture
async def adapter(postgres_container) -> AsyncIterator[PostgresAdapter]:
    # testcontainers returns postgresql+psycopg2:// — strip to plain postgresql://
    raw_url = postgres_container.get_connection_url()
    url = raw_url.replace("postgresql+psycopg2://", "postgresql://")
    schema = f"test_{uuid.uuid4().hex[:12]}"

    # Create the per-test schema via a one-shot connection.
    async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
        await conn.execute(f'CREATE SCHEMA "{schema}"')  # type: ignore[arg-type]

    scoped_url = f"{url}?options=-csearch_path%3D{schema}"
    a = PostgresAdapter(url=scoped_url, pool_min=1, pool_max=2)
    await a.open()
    await a.migrate()
    try:
        yield a
    finally:
        await a.close()
        async with await psycopg.AsyncConnection.connect(url, autocommit=True) as conn:
            await conn.execute(f'DROP SCHEMA "{schema}" CASCADE')  # type: ignore[arg-type]
