from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.credentials.crypto import decrypt, encrypt
from notesmcp.credentials.errors import CredentialsLockedError

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


class CredentialStore:
    """Encrypted per-source per-field credential storage.

    Locked when master_key is None: every read and write raises
    CredentialsLockedError so callers cannot silently mis-use a locked store.
    """

    def __init__(self, *, cache: UnifiedCache, master_key: str | None) -> None:
        self._cache = cache
        self._master_key = master_key

    @property
    def is_locked(self) -> bool:
        return not self._master_key

    def _require_key(self) -> str:
        if not self._master_key:
            raise CredentialsLockedError("master key not configured")
        return self._master_key

    async def set(self, source: str, key: str, value: str) -> None:
        mk = self._require_key()
        ct = encrypt(value, master_key=mk)
        now = datetime.now(UTC).isoformat()
        async with self._cache.connect() as conn:
            await conn.execute(
                "INSERT INTO credentials (source, key, value_encrypted, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(source, key) DO UPDATE SET "
                "value_encrypted=excluded.value_encrypted, "
                "updated_at=excluded.updated_at",
                (source, key, ct, now),
            )

    async def get(self, source: str, key: str) -> str | None:
        mk = self._require_key()
        async with (
            self._cache.connect() as conn,
            conn.execute(
                "SELECT value_encrypted FROM credentials WHERE source=? AND key=?",
                (source, key),
            ) as cur,
        ):
            row = await cur.fetchone()
        if row is None:
            return None
        return decrypt(row[0], master_key=mk)

    async def delete(self, source: str, key: str) -> None:
        self._require_key()
        async with self._cache.connect() as conn:
            await conn.execute("DELETE FROM credentials WHERE source=? AND key=?", (source, key))

    async def list_for(self, source: str) -> dict[str, str]:
        mk = self._require_key()
        async with (
            self._cache.connect() as conn,
            conn.execute(
                "SELECT key, value_encrypted FROM credentials WHERE source=?",
                (source,),
            ) as cur,
        ):
            rows = await cur.fetchall()
        return {k: decrypt(ct, master_key=mk) for (k, ct) in rows}


__all__ = ["CredentialStore"]
