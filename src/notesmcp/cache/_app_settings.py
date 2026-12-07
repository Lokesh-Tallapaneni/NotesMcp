"""App-level settings: one ``app_settings`` row per key (access control, sessions, instance id)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_UPSERT = (
    "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at"
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


class AppSettingsMixin(CacheHost):
    """Read and write ``app_settings`` rows by key."""

    async def list_app_settings(self) -> list[tuple[str, str, str]]:
        """Every row as ``(key, value, updated_at)``."""
        async with self._require_conn().execute(
            "SELECT key, value, updated_at FROM app_settings"
        ) as cur:
            return [(str(r[0]), str(r[1]), str(r[2])) async for r in cur]

    async def get_app_setting(self, key: str) -> str | None:
        async with self._require_conn().execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row[0]) if row is not None and row[0] is not None else None

    @writes
    async def set_app_setting(self, key: str, value: str) -> None:
        await self._require_conn().execute(_UPSERT, (key, value, _now()))

    @writes
    async def delete_app_setting(self, key: str) -> None:
        await self._require_conn().execute("DELETE FROM app_settings WHERE key = ?", (key,))

    @writes
    async def replace_app_settings(self, values: Mapping[str, str]) -> None:
        """Write ``values`` in one step: a failure leaves the old rows, never a partial set."""
        now = _now()
        conn = self._require_conn()
        await conn.execute(
            f"DELETE FROM app_settings WHERE key IN ({','.join('?' * len(values))})",
            tuple(values),
        )
        await conn.executemany(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
            [(key, value, now) for key, value in values.items()],
        )

    @writes
    async def update_app_counter(self, key: str) -> int:
        """Add one to the integer kept under ``key`` (starting from 1); returns the new value."""
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '1', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT), "
            "updated_at = excluded.updated_at",
            (key, _now()),
        )
        async with conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def ensure_app_setting(self, key: str, value: str) -> str:
        """The value stored under ``key``, storing ``value`` first when there is none."""
        conn = self._require_conn()
        await conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
            (key, value, _now()),
        )
        async with conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError(f"app setting {key} was not stored")
        return str(row[0])

    @writes
    async def prune_app_settings_below(self, prefix: str, value: int) -> None:
        """Drop the ``prefix`` rows whose integer value is below ``value`` (expired entries)."""
        await self._require_conn().execute(
            "DELETE FROM app_settings WHERE key LIKE ? AND CAST(value AS INTEGER) < ?",
            (prefix + "%", value),
        )
