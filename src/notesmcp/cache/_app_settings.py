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
        async with self._db.query("SELECT key, value, updated_at FROM app_settings") as cur:
            return [(str(r[0]), str(r[1]), str(r[2])) async for r in cur]

    async def get_app_setting(self, key: str) -> str | None:
        async with self._db.query("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return str(row[0]) if row is not None and row[0] is not None else None

    async def get_app_setting_row(self, key: str) -> tuple[str, str] | None:
        """The value under ``key`` and when it was last written, or None when there is none."""
        async with self._db.query(
            "SELECT value, updated_at FROM app_settings WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return (str(row[0]), str(row[1])) if row is not None else None

    @writes
    async def set_app_setting(self, key: str, value: str) -> None:
        await self._db.execute(_UPSERT, (key, value, _now()))

    @writes
    async def set_app_setting_if_unchanged(
        self, key: str, value: str, *, expected: tuple[str, str] | None
    ) -> bool:
        """Store ``value`` only if the row is still ``expected`` (value, updated_at) as read, or
        absent when ``expected`` is None; whether it was stored."""
        if expected is None:
            changed = await self._db.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT DO NOTHING",
                (key, value, _now()),
            )
        else:
            changed = await self._db.execute(
                "UPDATE app_settings SET value = ?, updated_at = ? "
                "WHERE key = ? AND value = ? AND updated_at = ?",
                (value, _now(), key, *expected),
            )
        return changed == 1

    @writes
    async def stamp_app_setting(self, key: str, value: str) -> bool:
        """Mark ``key`` written now if it still holds ``value``; whether it did."""
        changed = await self._db.execute(
            "UPDATE app_settings SET updated_at = ? WHERE key = ? AND value = ?",
            (_now(), key, value),
        )
        return changed == 1

    @writes
    async def delete_app_setting(self, key: str) -> None:
        await self._db.execute("DELETE FROM app_settings WHERE key = ?", (key,))

    @writes
    async def replace_app_settings(self, values: Mapping[str, str]) -> None:
        """Write ``values`` in one step: a failure leaves the old rows, never a partial set."""
        now = _now()
        db = self._db
        await db.execute(
            f"DELETE FROM app_settings WHERE key IN ({','.join('?' * len(values))})",
            tuple(values),
        )
        await db.executemany(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
            [(key, value, now) for key, value in values.items()],
        )

    @writes
    async def update_app_counter(self, key: str) -> int:
        """Add one to the integer kept under ``key`` (starting from 1); returns the new value."""
        db = self._db
        await db.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, '1', ?) "
            "ON CONFLICT(key) DO UPDATE SET "
            "value = CAST(CAST(app_settings.value AS INTEGER) + 1 AS TEXT), "
            "updated_at = excluded.updated_at",
            (key, _now()),
        )
        async with db.query("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def ensure_app_setting(self, key: str, value: str) -> str:
        """The value stored under ``key``, storing ``value`` first when there is none."""
        db = self._db
        await db.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT DO NOTHING",
            (key, value, _now()),
        )
        async with db.query("SELECT value FROM app_settings WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError(f"app setting {key} was not stored")
        return str(row[0])

    @writes
    async def prune_app_settings_below(self, prefix: str, value: int) -> None:
        """Drop the ``prefix`` rows whose integer value is below ``value`` (expired entries)."""
        await self._db.execute(
            "DELETE FROM app_settings WHERE key LIKE ? AND CAST(value AS INTEGER) < ?",
            (prefix + "%", value),
        )
