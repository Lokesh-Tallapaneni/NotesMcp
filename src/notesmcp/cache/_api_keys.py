"""API keys: one ``api_keys`` row per minted key, found by its public prefix."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_PUBLIC_COLUMNS = "prefix, label, created_at, last_used_at, revoked_at, scope, expires_at, kind"


class ApiKeysMixin(CacheHost):
    """Store, find, stamp and revoke API keys; the secret is only ever kept as a hash."""

    @writes
    async def insert_api_key(
        self,
        *,
        prefix: str,
        secret_sha256: bytes,
        label: str,
        created_at: str,
        scope: str,
        expires_at: str | None,
        kind: str,
    ) -> None:
        await self._require_conn().execute(
            "INSERT INTO api_keys "
            "(prefix, secret_sha256, label, created_at, scope, expires_at, kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (prefix, secret_sha256, label, created_at, scope, expires_at, kind),
        )

    async def get_active_api_key(self, prefix: str) -> dict[str, Any] | None:
        """The key with ``prefix`` and its secret hash, unless it was revoked."""
        async with self._require_conn().execute(
            f"SELECT secret_sha256, {_PUBLIC_COLUMNS} FROM api_keys "
            "WHERE prefix = ? AND revoked_at IS NULL",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    @writes
    async def stamp_api_key_used(self, prefix: str, at: str) -> None:
        await self._require_conn().execute(
            "UPDATE api_keys SET last_used_at = ? WHERE prefix = ?", (at, prefix)
        )

    async def list_api_keys(self) -> list[dict[str, Any]]:
        """Every key without its secret hash: active first, newest first."""
        async with self._require_conn().execute(
            f"SELECT {_PUBLIC_COLUMNS} FROM api_keys "
            "ORDER BY revoked_at IS NULL DESC, created_at DESC"
        ) as cur:
            return [dict(r) async for r in cur]

    @writes
    async def mark_api_key_revoked(self, prefix: str, at: str) -> bool:
        """Revoke the active key with ``prefix``; False when there is none."""
        cur = await self._require_conn().execute(
            "UPDATE api_keys SET revoked_at = ? WHERE prefix = ? AND revoked_at IS NULL",
            (at, prefix),
        )
        return cur.rowcount > 0

    async def has_active_api_key(self) -> bool:
        async with self._require_conn().execute(
            "SELECT 1 FROM api_keys WHERE revoked_at IS NULL LIMIT 1"
        ) as cur:
            return await cur.fetchone() is not None
