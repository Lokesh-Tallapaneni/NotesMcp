"""Saved provider credentials: one encrypted ``credentials`` row per (source, field)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


class CredentialsMixin(CacheHost):
    """Ciphertexts in and out; encryption and keys stay in ``credentials.store``."""

    async def list_credential_rows(self, source: str | None = None) -> list[tuple[str, str, bytes]]:
        """``(source, key, ciphertext)`` rows, of one source when given, by source then key."""
        where, params = ("WHERE source = ? ", (source,)) if source is not None else ("", ())
        async with self._require_conn().execute(
            f"SELECT source, key, value_encrypted FROM credentials {where}ORDER BY source, key",
            params,
        ) as cur:
            return [(str(r[0]), str(r[1]), bytes(r[2])) async for r in cur]

    async def list_credential_ciphertexts_not_starting(self, prefix: bytes) -> list[bytes]:
        """Ciphertexts whose first byte is not ``prefix`` (rows in an older format)."""
        async with self._require_conn().execute(
            "SELECT value_encrypted FROM credentials WHERE substr(value_encrypted, 1, 1) != ?",
            (prefix,),
        ) as cur:
            return [bytes(r[0]) async for r in cur]

    async def get_credential(self, source: str, key: str) -> bytes | None:
        async with self._require_conn().execute(
            "SELECT value_encrypted FROM credentials WHERE source = ? AND key = ?", (source, key)
        ) as cur:
            row = await cur.fetchone()
        return bytes(row[0]) if row is not None else None

    async def has_credentials(self) -> bool:
        async with self._require_conn().execute("SELECT 1 FROM credentials LIMIT 1") as cur:
            return await cur.fetchone() is not None

    @writes
    async def set_credential(self, source: str, key: str, ciphertext: bytes) -> None:
        await self._require_conn().execute(
            "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(source, key) DO UPDATE SET "
            "value_encrypted = excluded.value_encrypted, updated_at = excluded.updated_at",
            (source, key, ciphertext, datetime.now(UTC).isoformat()),
        )

    @writes
    async def replace_credential_ciphertexts(self, rows: Iterable[tuple[str, str, bytes]]) -> None:
        """Rewrite each ``(source, key)`` row's ciphertext, as one step."""
        await self._require_conn().executemany(
            "UPDATE credentials SET value_encrypted = ? WHERE source = ? AND key = ?",
            [(ciphertext, source, key) for source, key, ciphertext in rows],
        )

    @writes
    async def delete_credential(self, source: str, key: str) -> None:
        await self._require_conn().execute(
            "DELETE FROM credentials WHERE source = ? AND key = ?", (source, key)
        )

    @writes
    async def delete_credentials(self, source: str) -> list[str]:
        """Remove every field of ``source``; returns the keys that were stored."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT key FROM credentials WHERE source = ? ORDER BY key", (source,)
        ) as cur:
            keys = [str(r[0]) async for r in cur]
        await conn.execute("DELETE FROM credentials WHERE source = ?", (source,))
        return keys
