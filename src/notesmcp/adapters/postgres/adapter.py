from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from notesmcp.core.errors import AdapterError

logger = logging.getLogger(__name__)

_BACKEND = "postgres"
_MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class PostgresAdapter:
    """Async Postgres-backed StorageAdapter via psycopg3 + AsyncConnectionPool."""

    def __init__(self, *, url: str, pool_min: int = 1, pool_max: int = 10) -> None:
        self._url = url
        self._pool_min = pool_min
        self._pool_max = pool_max
        self._pool: AsyncConnectionPool | None = None

    async def open(self) -> None:
        self._pool = AsyncConnectionPool(
            conninfo=self._url,
            min_size=self._pool_min,
            max_size=self._pool_max,
            kwargs={"autocommit": True, "row_factory": dict_row},
            open=False,
        )
        await self._pool.open()
        host = urlsplit(self._url).hostname or "?"
        logger.info(
            "opened postgres pool",
            extra={
                "backend": _BACKEND,
                "url_host": host,
                "pool_min": self._pool_min,
                "pool_max": self._pool_max,
            },
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    def _require_pool(self) -> AsyncConnectionPool:
        if self._pool is None:
            raise AdapterError(backend=_BACKEND, message="adapter not opened")
        return self._pool

    async def migrate(self) -> None:
        pool = self._require_pool()
        async with pool.connection() as conn:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS _schema_version "
                "(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL)"
            )
            async with conn.cursor() as cur:
                await cur.execute("SELECT version FROM _schema_version")
                rows = await cur.fetchall()
                applied = {row["version"] for row in rows}  # type: ignore[call-overload]
            for migration in sorted(_MIGRATIONS_DIR.glob("*.sql")):
                version = int(migration.stem.split("_", 1)[0])
                if version in applied:
                    continue
                sql = migration.read_text(encoding="utf-8")
                try:
                    async with conn.transaction():
                        await conn.execute(sql)
                        await conn.execute(
                            "INSERT INTO _schema_version(version, applied_at) VALUES (%s, %s)",
                            (version, datetime.now(UTC)),
                        )
                except psycopg.Error as e:
                    raise AdapterError(
                        backend=_BACKEND,
                        message=f"migration {version} failed: {e}",
                    ) from e

    async def schema_versions(self) -> list[int]:
        pool = self._require_pool()
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute("SELECT version FROM _schema_version ORDER BY version")
            rows = await cur.fetchall()
            return [row["version"] for row in rows]  # type: ignore[call-overload]
