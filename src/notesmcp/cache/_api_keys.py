"""API keys: one ``api_keys`` row per minted key, found by its public prefix."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

# A key's public view: its row plus its limits (no row in api_key_limits: an unlimited key).
_PUBLIC_COLUMNS = (
    "k.prefix, k.label, k.created_at, k.last_used_at, k.revoked_at, k.scope, k.expires_at, "
    "k.kind, l.actions, COALESCE(l.fenced, 0) AS fenced, d.name AS device_name"
)
_KEYS_WITH_LIMITS = (
    "api_keys k LEFT JOIN api_key_limits l ON l.key_prefix = k.prefix "
    "LEFT JOIN api_key_devices d ON d.key_prefix = k.prefix"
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
        await self._db.execute(
            "INSERT INTO api_keys "
            "(prefix, secret_sha256, label, created_at, scope, expires_at, kind) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (prefix, secret_sha256, label, created_at, scope, expires_at, kind),
        )
        await self.replace_api_key_limits(prefix, projects, actions_json)

    @writes
    async def set_api_key_limits(
        self, prefix: str, projects: Sequence[tuple[str, str]], actions_json: str | None
    ) -> bool:
        """Replace an active key's project fence and action list; False when there is none."""
        async with self._db.query(
            "SELECT 1 FROM api_keys WHERE prefix = ? AND revoked_at IS NULL", (prefix,)
        ) as cur:
            if await cur.fetchone() is None:
                return False
        await self.replace_api_key_limits(prefix, projects, actions_json)
        return True

    @writes
    async def replace_api_key_limits(
        self, prefix: str, projects: Sequence[tuple[str, str]], actions_json: str | None
    ) -> None:
        """Write a key's limits over whatever it had; no fence and no action list: no row."""
        db = self._db
        await db.execute("DELETE FROM api_key_projects WHERE key_prefix = ?", (prefix,))
        await db.execute("DELETE FROM api_key_limits WHERE key_prefix = ?", (prefix,))
        if not projects and actions_json is None:
            return
        await db.execute(
            "INSERT INTO api_key_limits (key_prefix, actions, fenced) VALUES (?, ?, ?)",
            (prefix, actions_json, int(bool(projects))),
        )
        await db.executemany(
            "INSERT INTO api_key_projects (key_prefix, project_id, access) VALUES (?, ?, ?)",
            [(prefix, project_id, access) for project_id, access in projects],
        )

    @writes
    async def add_missing_api_key_limits(self, prefix: str, of_prefix: str) -> bool:
        """Give key ``prefix`` each limit of ``of_prefix`` it has none of its own for: the project
        fence (one whose projects are all gone too, which reaches nothing) and the action list.
        Returns whether there was any."""
        db = self._db
        own = await db.fetch_one(
            "SELECT actions, fenced FROM api_key_limits WHERE key_prefix = ?", (prefix,)
        )
        kept = await db.fetch_one(
            "SELECT actions, fenced FROM api_key_limits WHERE key_prefix = ?", (of_prefix,)
        )
        actions, fenced = (None, 0) if own is None else (own[0], own[1])
        if kept is None or not (
            (kept[0] is not None and actions is None) or (kept[1] and not fenced)
        ):
            return False
        await db.execute(
            "INSERT INTO api_key_limits (key_prefix, actions, fenced) VALUES (?, ?, ?) "
            "ON CONFLICT (key_prefix) DO UPDATE SET actions = excluded.actions, "
            "fenced = excluded.fenced",
            (prefix, kept[0] if actions is None else actions, int(fenced or kept[1])),
        )
        if not fenced:
            await db.execute(
                "INSERT INTO api_key_projects (key_prefix, project_id, access) "
                "SELECT ?, project_id, access FROM api_key_projects WHERE key_prefix = ?",
                (prefix, of_prefix),
            )
        return True

    async def is_api_key_fenced(self, prefix: str) -> bool:
        """Whether the key is kept to some projects, also when those are all gone."""
        row = await self._db.fetch_one(
            "SELECT 1 FROM api_key_limits WHERE key_prefix = ? AND fenced = 1", (prefix,)
        )
        return row is not None

    async def has_api_key_limits(self, prefix: str) -> bool:
        """Whether the key is limited to some projects or actions."""
        row = await self._db.fetch_one(
            "SELECT 1 FROM api_key_limits WHERE key_prefix = ?", (prefix,)
        )
        return row is not None

    async def list_api_key_projects(
        self, prefixes: Sequence[str]
    ) -> dict[str, list[tuple[str, str]]]:
        """Each key's fenced ``(project_id, access)`` pairs; keys without a fence are absent."""
        if not prefixes:
            return {}
        fences: dict[str, list[tuple[str, str]]] = {}
        async with self._db.query(
            "SELECT key_prefix, project_id, access FROM api_key_projects "
            f"WHERE key_prefix IN ({','.join('?' * len(prefixes))}) ORDER BY project_id",
            list(prefixes),
        ) as cur:
            async for row in cur:
                fences.setdefault(str(row[0]), []).append((str(row[1]), str(row[2])))
        return fences

    async def get_active_api_key(self, prefix: str) -> dict[str, Any] | None:
        """The key with ``prefix``, its secret hash and its limits, unless it was revoked."""
        async with self._db.query(
            f"SELECT k.secret_sha256, h.replaces, {_PUBLIC_COLUMNS} FROM {_KEYS_WITH_LIMITS} "
            "LEFT JOIN api_key_handovers h ON h.prefix = k.prefix "
            "WHERE k.prefix = ? AND k.revoked_at IS NULL",
            (prefix,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def list_person_key_prefixes(self, prefixes: list[str]) -> set[str]:
        """The prefixes among ``prefixes`` that are unrevoked person keys, in one read."""
        if not prefixes:
            return set()
        marks = ", ".join("?" for _ in prefixes)
        async with self._db.query(
            f"SELECT prefix FROM api_keys WHERE prefix IN ({marks}) AND revoked_at IS NULL "
            "AND kind = 'person'",
            prefixes,
        ) as cur:
            return {str(r["prefix"]) async for r in cur}

    @writes
    async def stamp_api_key_used(self, prefix: str, at: str) -> None:
        await self._db.execute(
            "UPDATE api_keys SET last_used_at = ? WHERE prefix = ?", (at, prefix)
        )

    @writes
    async def set_api_key_device(self, prefix: str, name: str) -> None:
        await self._db.execute(
            "INSERT INTO api_key_devices (key_prefix, name) VALUES (?, ?) "
            "ON CONFLICT (key_prefix) DO UPDATE SET name = excluded.name",
            (prefix, name),
        )

    async def list_api_keys(self, *, revoked_since: str | None = None) -> list[dict[str, Any]]:
        """Keys without their secret hash, active first, newest first: every key, or with
        ``revoked_since`` the unrevoked ones and those revoked at or after it."""
        where = ""
        params: tuple[str, ...] = ()
        if revoked_since is not None:
            where, params = "WHERE k.revoked_at IS NULL OR k.revoked_at >= ? ", (revoked_since,)
        async with self._db.query(
            f"SELECT {_PUBLIC_COLUMNS} FROM {_KEYS_WITH_LIMITS} {where}"
            "ORDER BY k.revoked_at IS NULL DESC, k.created_at DESC",
            params,
        ) as cur:
            return [dict(r) async for r in cur]

    @writes
    async def mark_api_key_revoked(self, prefix: str, at: str) -> bool:
        """Revoke the active key with ``prefix``; False when there is none."""
        changed = await self._db.execute(
            "UPDATE api_keys SET revoked_at = ? WHERE prefix = ? AND revoked_at IS NULL",
            (at, prefix),
        )
        return changed > 0

    @writes
    async def mark_api_key_revoked_if_unused(self, prefix: str, at: str) -> bool:
        """Revoke the active key with ``prefix`` only if it was never used; whether it was."""
        changed = await self._db.execute(
            "UPDATE api_keys SET revoked_at = ? "
            "WHERE prefix = ? AND revoked_at IS NULL AND last_used_at IS NULL",
            (at, prefix),
        )
        return changed > 0

    @writes
    async def add_api_key_handover(self, prefix: str, replaces: str) -> None:
        """Record that key ``prefix`` replaces key ``replaces`` once it is first used."""
        await self._db.execute(
            "INSERT INTO api_key_handovers (prefix, replaces) VALUES (?, ?)", (prefix, replaces)
        )

    async def list_api_key_handovers_to(self, replaces: str) -> list[str]:
        """The keys made to replace key ``replaces`` that were not used yet."""
        async with self._db.query(
            "SELECT prefix FROM api_key_handovers WHERE replaces = ?", (replaces,)
        ) as cur:
            return [str(r["prefix"]) async for r in cur]

    @writes
    async def mark_api_key_handed_over(self, prefix: str, at: str) -> str | None:
        """Key ``prefix`` was used: revoke the key it replaces and end the handover; the revoked
        key's prefix, or None when it was already gone."""
        async with self._db.query(
            "SELECT replaces FROM api_key_handovers WHERE prefix = ?", (prefix,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        old = str(row["replaces"])
        await self._db.execute("DELETE FROM api_key_handovers WHERE prefix = ?", (prefix,))
        revoked = await self.mark_api_key_revoked(old, at)
        return old if revoked else None

    async def has_active_agent_key(self) -> bool:
        async with self._db.query(
            "SELECT 1 FROM api_keys WHERE revoked_at IS NULL AND kind = 'agent' LIMIT 1"
        ) as cur:
            return await cur.fetchone() is not None

    async def has_active_api_key(self) -> bool:
        async with self._db.query("SELECT 1 FROM api_keys WHERE revoked_at IS NULL LIMIT 1") as cur:
            return await cur.fetchone() is not None
