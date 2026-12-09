"""API keys: one ``api_keys`` row per minted key, found by its public prefix."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_PUBLIC_COLUMNS = (
    "prefix, label, created_at, last_used_at, revoked_at, scope, expires_at, kind, actions, fenced"
)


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
        projects: Sequence[tuple[str, str]] = (),
        actions_json: str | None = None,
    ) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO api_keys "
            "(prefix, secret_sha256, label, created_at, scope, expires_at, kind, actions, fenced) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                prefix,
                secret_sha256,
                label,
                created_at,
                scope,
                expires_at,
                kind,
                actions_json,
                int(bool(projects)),
            ),
        )
        await self._write_key_projects(prefix, projects)

    @writes
    async def set_api_key_fence(
        self, prefix: str, projects: Sequence[tuple[str, str]], actions_json: str | None
    ) -> bool:
        """Replace a key's project fence and action list; False when no active key has it."""
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE api_keys SET actions = ?, fenced = ? WHERE prefix = ? AND revoked_at IS NULL",
            (actions_json, int(bool(projects)), prefix),
        )
        if cur.rowcount == 0:
            return False
        await conn.execute("DELETE FROM api_key_projects WHERE key_prefix = ?", (prefix,))
        await self._write_key_projects(prefix, projects)
        return True

    async def _write_key_projects(self, prefix: str, projects: Sequence[tuple[str, str]]) -> None:
        if projects:
            await self._require_conn().executemany(
                "INSERT INTO api_key_projects (key_prefix, project_id, access) VALUES (?, ?, ?)",
                [(prefix, project_id, access) for project_id, access in projects],
            )

    async def list_api_key_projects(
        self, prefixes: Sequence[str]
    ) -> dict[str, list[tuple[str, str]]]:
        """Each key's fenced ``(project_id, access)`` pairs; keys without a fence are absent."""
        if not prefixes:
            return {}
        fences: dict[str, list[tuple[str, str]]] = {}
        async with self._require_conn().execute(
            "SELECT key_prefix, project_id, access FROM api_key_projects "
            f"WHERE key_prefix IN ({','.join('?' * len(prefixes))}) ORDER BY project_id",
            list(prefixes),
        ) as cur:
            async for row in cur:
                fences.setdefault(str(row[0]), []).append((str(row[1]), str(row[2])))
        return fences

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
