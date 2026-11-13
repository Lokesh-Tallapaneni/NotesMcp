"""Sync checkpoints, the item change log with its review queue, and idempotency keys."""

from __future__ import annotations

import json
import logging
from contextlib import _AsyncGeneratorContextManager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar

import aiosqlite

logger = logging.getLogger(__name__)


class ChangesMixin:
    """Sync checkpoints, the item change log with its review queue, and idempotency keys."""

    if TYPE_CHECKING:

        def _require_conn(self) -> aiosqlite.Connection: ...

        def transaction(self) -> _AsyncGeneratorContextManager[aiosqlite.Connection]: ...

        _change_writes: int

    async def get_sync_checkpoint(self, key: str) -> str | None:
        """How far a source has ingested, or None before its first run completes a page."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT checkpoint FROM sync_checkpoints WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["checkpoint"]) if row else None

    async def set_sync_checkpoint(self, key: str, checkpoint: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO sync_checkpoints (key, checkpoint, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET checkpoint = excluded.checkpoint, "
            "updated_at = excluded.updated_at",
            (key, checkpoint, datetime.now(UTC).isoformat()),
        )

    async def clear_sync_checkpoints(self, source: str) -> None:
        """Forget progress for ``source`` (and its per-repo keys) so the next sync is a full one."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM sync_checkpoints WHERE key = ? OR key LIKE ?", (source, f"{source}:%")
        )

    async def record_item_change(
        self,
        *,
        item_id: str,
        op: str,
        actor_prefix: str,
        actor_label: str,
        request_id: str | None,
        diff: dict[str, Any] | None = None,
    ) -> None:
        """Append one row to the change log; rows older than 90 days are pruned now and then."""
        conn = self._require_conn()
        now = datetime.now(UTC)
        await conn.execute(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                op,
                actor_prefix,
                actor_label,
                request_id,
                now.isoformat(),
                json.dumps(diff) if diff else None,
            ),
        )
        self._change_writes += 1
        if self._change_writes % 200 == 0:
            await conn.execute(
                "DELETE FROM item_changes WHERE at < ?", ((now - timedelta(days=90)).isoformat(),)
            )

    HUMAN_ACTORS: ClassVar[tuple[str, ...]] = ("local", "system")

    async def list_unreviewed_changes(self, *, limit: int = 100) -> list[dict[str, Any]]:
        """Changes made by API keys (not the dashboard) that nobody has accepted or reverted."""
        conn = self._require_conn()
        marks = ",".join("?" * len(self.HUMAN_ACTORS))
        async with conn.execute(
            "SELECT c.*, i.title AS item_title, i.source AS item_source FROM item_changes c "
            "LEFT JOIN items i ON i.id = c.item_id "
            "WHERE c.reviewed_at IS NULL AND c.diff IS NOT NULL "
            f"AND c.actor_prefix NOT IN ({marks}) "
            "ORDER BY c.id DESC LIMIT ?",
            (*self.HUMAN_ACTORS, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def accept_unreviewed_changes(self, *, limit: int) -> int:
        """Accept the newest ``limit`` unreviewed key changes in one statement; returns how many."""
        conn = self._require_conn()
        marks = ",".join("?" * len(self.HUMAN_ACTORS))
        cur = await conn.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = 'accepted' WHERE id IN ("
            "SELECT id FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND actor_prefix NOT IN ({marks}) ORDER BY id DESC LIMIT ?)",
            (datetime.now(UTC).isoformat(), *self.HUMAN_ACTORS, limit),
        )
        return cur.rowcount

    async def count_unreviewed_changes(self) -> int:
        conn = self._require_conn()
        marks = ",".join("?" * len(self.HUMAN_ACTORS))
        async with conn.execute(
            "SELECT COUNT(*) FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND actor_prefix NOT IN ({marks})",
            self.HUMAN_ACTORS,
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def get_change(self, change_id: int) -> dict[str, Any] | None:
        conn = self._require_conn()
        async with conn.execute("SELECT * FROM item_changes WHERE id = ?", (change_id,)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def mark_change_reviewed(self, change_id: int, state: str) -> bool:
        """Record a review outcome (``accepted`` or ``reverted``); False if already reviewed."""
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = ? "
            "WHERE id = ? AND reviewed_at IS NULL",
            (datetime.now(UTC).isoformat(), state, change_id),
        )
        return cur.rowcount > 0

    async def list_changes(
        self, *, limit: int = 50, offset: int = 0, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """The change log newest first, joined with item titles, for the Activity page."""
        conn = self._require_conn()
        where, params = "", []
        if since is not None:
            where, params = "WHERE c.at >= ?", [since.isoformat()]
        async with conn.execute(
            "SELECT c.*, i.title AS item_title, i.source AS item_source FROM item_changes c "
            f"LEFT JOIN items i ON i.id = c.item_id {where} ORDER BY c.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        ) as cur:
            return [dict(r) async for r in cur]

    async def changes_by_actor_since(self, since: datetime) -> dict[str, int]:
        """``{actor_prefix: number of logged changes}`` made at or after ``since``."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT actor_prefix, COUNT(*) AS n FROM item_changes WHERE at >= ? "
            "GROUP BY actor_prefix",
            (since.isoformat(),),
        ) as cur:
            return {str(r["actor_prefix"]): int(r["n"]) async for r in cur}

    async def last_change_by_actor(self) -> dict[str, dict[str, Any]]:
        """The most recent change made by each key prefix (for the "connected agents" panel)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT c.* FROM item_changes c JOIN ("
            "SELECT actor_prefix, MAX(id) AS mid FROM item_changes GROUP BY actor_prefix) m "
            "ON m.mid = c.id"
        ) as cur:
            return {str(r["actor_prefix"]): dict(r) async for r in cur}

    async def list_item_changes(self, item_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        """Changes to one item, newest first."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT * FROM item_changes WHERE item_id = ? ORDER BY id DESC LIMIT ?",
            (item_id, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def latest_changes(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The most recent change per item, for list views that show who touched what."""
        if not item_ids:
            return {}
        conn = self._require_conn()
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with conn.execute(
                "SELECT c.* FROM item_changes c JOIN ("
                "SELECT item_id, MAX(id) AS mid FROM item_changes "
                f"WHERE item_id IN ({placeholders}) GROUP BY item_id) m ON m.mid = c.id",
                chunk,
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = dict(row)
        return out

    async def get_idempotent_item_id(self, key: str) -> str | None:
        """Item id recorded for an idempotency key, or None."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT item_id FROM idempotency_keys WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["item_id"]) if row else None

    async def record_idempotency_key(self, *, key: str, item_id: str, now: datetime) -> None:
        """Remember ``key`` -> ``item_id``; keys older than a day are dropped."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM idempotency_keys WHERE created_at < ?",
            ((now - timedelta(days=1)).isoformat(),),
        )
        await conn.execute(
            "INSERT OR IGNORE INTO idempotency_keys (key, item_id, created_at) VALUES (?, ?, ?)",
            (key, item_id, now.isoformat()),
        )
