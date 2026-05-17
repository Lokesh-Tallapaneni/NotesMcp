import asyncio
import os
import sys
import uuid
from collections.abc import AsyncIterator

import psycopg
import pytest
import pytest_asyncio
from testcontainers.postgres import PostgresContainer

from notesmcp.adapters.postgres.adapter import PostgresAdapter

_SKIP = os.environ.get("NOTESMCP_SKIP_POSTGRES") == "1"

# psycopg3 async requires SelectorEventLoop on Windows (ProactorEventLoop not supported).
if sys.platform == "win32":

    @pytest.fixture(scope="session")
    def event_loop_policy():
        return asyncio.WindowsSelectorEventLoopPolicy()


@pytest.fixture(scope="session")
def postgres_container():
    if _SKIP:
        pytest.skip("NOTESMCP_SKIP_POSTGRES=1")
    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg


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
