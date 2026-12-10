"""Sync checkpoints and the item change log with its review queue."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql
from notesmcp.core.sync_changes import SOURCE_ACTOR_PREFIX

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

_SYNC_STATE_PREFIX = "source_sync_state:"

# Tag renames, merges and deletes are logged (as item_id "tag:<id>") but are not item edits that
# can be reverted, so the review queue and its count leave them out.
_NOT_TAG = "item_id NOT LIKE 'tag:%'"

# The Activity log. Tags are joined on t.id itself, so each row looks its tag up by key; pages
# continue below an id (keyset), so changes logged between pages never repeat a row.
LIST_CHANGES_SQL = (
    "SELECT c.*, COALESCE(i.title, 'Tag ' || t.name, '(deleted item)') AS item_title, "
    "i.source AS item_source, i.is_task AS item_is_task, i.id IS NOT NULL AS item_exists "
    "FROM item_changes c "
    "LEFT JOIN items i ON i.id = c.item_id "
    "LEFT JOIN tags t ON c.item_id LIKE 'tag:%' AND t.id = substr(c.item_id, 5) "
    "{where} ORDER BY c.id DESC LIMIT ?"
)


def _notify(listener: Callable[[dict[str, Any]], None], event: dict[str, Any]) -> None:
    """Hand ``event`` to the live-update listener; its failure must not fail the write."""
    try:
        listener(event)
    except Exception:
        logger.exception("change_listener_failed", extra={"item_id": event.get("item_id")})


class ChangesMixin(CacheHost):
    """Sync checkpoints and the item change log with its review queue."""

    _change_listener: Callable[[dict[str, Any]], None] | None

    async def get_sync_checkpoint(self, key: str) -> str | None:
        """How far a source has ingested, or None before its first run completes a page."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT checkpoint FROM sync_checkpoints WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["checkpoint"]) if row else None

    @writes
    async def set_sync_checkpoint(self, key: str, checkpoint: str) -> None:
        conn = self._require_conn()
        await conn.execute(
            "INSERT INTO sync_checkpoints (key, checkpoint, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET checkpoint = excluded.checkpoint, "
            "updated_at = excluded.updated_at",
            (key, checkpoint, datetime.now(UTC).isoformat()),
        )

    @writes
    async def clear_sync_checkpoints(self, source: str) -> None:
        """Forget progress for ``source`` (and its per-repo keys) so the next sync is a full one."""
        conn = self._require_conn()
        await conn.execute(
            "DELETE FROM sync_checkpoints WHERE key = ? OR key LIKE ?", (source, f"{source}:%")
        )

    async def get_source_sync_state(self, source: str) -> tuple[datetime | None, str | None]:
        """The last successful sync time and last error recorded for ``source``."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (_SYNC_STATE_PREFIX + source,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None, None
        state = json.loads(row["value"])
        last = state.get("last_sync_at")
        return (datetime.fromisoformat(last) if last else None), state.get("last_error")

    @writes
    async def set_source_sync_state(
        self, source: str, *, last_sync_at: datetime | None, last_error: str | None
    ) -> None:
        """Persist a source's sync outcome so it survives a restart."""
        conn = self._require_conn()
        value = json.dumps(
            {
                "last_sync_at": last_sync_at.isoformat() if last_sync_at else None,
                "last_error": last_error,
            }
        )
        await conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (_SYNC_STATE_PREFIX + source, value, datetime.now(UTC).isoformat()),
        )

    @writes
    async def record_item_change(
        self,
        *,
        item_id: str,
        op: str,
        actor_prefix: str,
        actor_label: str,
        request_id: str | None,
        by_agent: bool,
        diff: dict[str, Any] | None = None,
    ) -> None:
        """Append one row to the change log (the ``prune_change_log`` job drops old ones).

        A reviewable change made in the same request, by the same key, to the same item as an
        earlier one still awaiting review is folded into that row, so one ``update_item`` that
        sets several fields is one entry to accept or revert.
        """
        conn = self._require_conn()
        now = datetime.now(UTC)
        if diff and request_id and not op.startswith("refused:"):
            async with conn.execute(
                "SELECT id, diff FROM item_changes WHERE item_id = ? AND request_id = ? "
                "AND actor_prefix = ? AND reviewed_at IS NULL AND diff IS NOT NULL "
                "ORDER BY id DESC LIMIT 1",
                (item_id, request_id, actor_prefix),
            ) as cur:
                earlier = await cur.fetchone()
            if earlier is not None:
                merged: dict[str, Any] = json.loads(earlier["diff"])
                for field, (before, after) in diff.items():
                    merged[field] = [merged[field][0] if field in merged else before, after]
                kept = {k: v for k, v in merged.items() if v[0] != v[1]}
                await conn.execute(
                    "UPDATE item_changes SET diff = ?, at = ? WHERE id = ?",
                    (json.dumps(kept) if kept else None, now.isoformat(), earlier["id"]),
                )
                self._announce_change(item_id, op, actor_label, by_agent)
                return
        await conn.execute(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff, by_agent) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                op,
                actor_prefix,
                actor_label,
                request_id,
                now.isoformat(),
                json.dumps(diff) if diff else None,
                int(by_agent),
            ),
        )
        self._announce_change(item_id, op, actor_label, by_agent)

    @writes
    async def record_sync_changes(
        self, *, source: str, label: str, changes: list[tuple[str, str, dict[str, Any] | None]]
    ) -> None:
        """Log what a sync wrote, as ``(item_id, op, diff)``, inside the write that made it.

        No live event per row: the sync tells open pages once, when it has finished.
        """
        if not changes:
            return
        at = datetime.now(UTC).isoformat()
        await self._require_conn().executemany(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff, by_agent) "
            "VALUES (?, ?, ?, ?, NULL, ?, ?, 0)",
            [
                (
                    item_id,
                    op,
                    f"{SOURCE_ACTOR_PREFIX}{source}",
                    label,
                    at,
                    json.dumps(diff) if diff else None,
                )
                for item_id, op, diff in changes
            ],
        )

    @writes
    async def prune_change_log(self, now: datetime | None = None) -> None:
        """Drop change entries older than 90 days: at startup and as a scheduled job.

        Kept regardless of age: a change still waiting in Review (same test as the review queue),
        each item's ``add_item`` entry, which is where "created by" comes from, and every entry a
        webhook has not read yet, so one turned back on resumes with nothing lost.
        """
        cutoff = (now or datetime.now(UTC)) - timedelta(days=90)
        await self._require_conn().execute(
            "DELETE FROM item_changes WHERE at < ? AND op <> 'add_item' "
            f"AND NOT (reviewed_at IS NULL AND diff IS NOT NULL AND by_agent = 1 AND {_NOT_TAG}) "
            # A webhook, on or off, has not read past its cursor yet: keep what it will send.
            "AND NOT EXISTS (SELECT 1 FROM webhooks w WHERE w.cursor < item_changes.id)",
            (cutoff.isoformat(),),
        )

    async def record_refusal(
        self,
        *,
        item_id: str,
        op: str,
        needed: str,
        actor_prefix: str,
        actor_label: str,
        by_agent: bool,
        request_id: str | None,
        require_item: bool = True,
    ) -> bool:
        """Log that an actor was refused ``op`` on an item, as ``refused:<op>:<needed>``.

        With ``require_item`` an id that does not exist is not logged; returns whether it was.
        """
        if require_item:
            conn = self._require_conn()
            async with conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)) as cur:
                if await cur.fetchone() is None:
                    return False
        await self.record_item_change(
            item_id=item_id,
            op=f"refused:{op}:{needed}",
            actor_prefix=actor_prefix,
            actor_label=actor_label,
            request_id=request_id,
            by_agent=by_agent,
        )
        return True

    def _announce_change(self, item_id: str, op: str, actor_label: str, by_agent: bool) -> None:
        """Tell the live-update listener that data changed (a refused write changes nothing).

        Inside a transaction the event waits for COMMIT and is dropped on rollback.
        """
        listener = self._change_listener
        if listener is None or op.startswith("refused:"):
            return
        event = {
            "type": "item_changed",
            "item_id": item_id,
            "op": op,
            "actor": actor_label,
            "by_agent": by_agent,
        }
        block = self._current_transaction()
        if block is None:
            _notify(listener, event)
        else:
            block.on_commit(lambda: _notify(listener, event))

    async def list_unreviewed_changes(
        self, *, limit: int = 100, before_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Changes made by agents that nobody has accepted or reverted, newest first, below
        ``before_id`` when given (a review between pages cannot skip a row)."""
        conn = self._require_conn()
        below, params = ("AND c.id < ? ", [before_id]) if before_id is not None else ("", [])
        fence, fence_params = fenced_items_sql(self._fence, "c.item_id")
        async with conn.execute(
            "SELECT c.*, i.title AS item_title, i.source AS item_source, i.is_task AS item_is_task "
            "FROM item_changes c LEFT JOIN items i ON i.id = c.item_id "
            "WHERE c.reviewed_at IS NULL AND c.diff IS NOT NULL AND c.by_agent = 1 "
            f"AND c.{_NOT_TAG}{fence} {below}"
            "ORDER BY c.id DESC LIMIT ?",
            (*fence_params, *params, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    @writes
    async def accept_unreviewed_changes(self, *, limit: int) -> int:
        """Accept the newest ``limit`` unreviewed agent changes at once; returns how many."""
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = 'accepted' WHERE id IN ("
            "SELECT id FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND by_agent = 1 AND {_NOT_TAG} ORDER BY id DESC LIMIT ?)",
            (datetime.now(UTC).isoformat(), limit),
        )
        return cur.rowcount

    async def count_unreviewed_changes(self) -> int:
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            "SELECT COUNT(*) FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND by_agent = 1 AND {_NOT_TAG}{fence}",
            fence_params,
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def count_unreviewed_completions(self, since: datetime) -> int:
        """Tasks an agent completed since ``since`` that are still done and not yet reviewed."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "c.item_id")
        async with conn.execute(
            "SELECT COUNT(DISTINCT c.item_id) FROM item_changes c JOIN items i ON i.id = c.item_id "
            "WHERE c.reviewed_at IS NULL AND c.by_agent = 1 AND c.op = 'mark_done' "
            f"AND i.done = 1 AND datetime(i.done_at) >= datetime(?){fence}",
            (since.isoformat(), *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def get_change(self, change_id: int) -> dict[str, Any] | None:
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT * FROM item_changes WHERE id = ?{fence}", (change_id, *fence_params)
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    @writes
    async def mark_change_reviewed(self, change_id: int, state: str) -> bool:
        """Record a review outcome (``accepted`` or ``reverted``); False if already reviewed."""
        conn = self._require_conn()
        cur = await conn.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = ? "
            "WHERE id = ? AND reviewed_at IS NULL",
            (datetime.now(UTC).isoformat(), state, change_id),
        )
        return cur.rowcount > 0

    @writes
    async def dismiss_changes_for_items(self, item_ids: list[str]) -> None:
        """Close the review of changes to items that no longer exist (there is nothing to keep)."""
        if not item_ids:
            return
        conn = self._require_conn()
        now = datetime.now(UTC).isoformat()
        for chunk in chunks(item_ids):
            marks = ",".join("?" * len(chunk))
            await conn.execute(
                "UPDATE item_changes SET reviewed_at = ?, review_state = 'dismissed' "
                f"WHERE reviewed_at IS NULL AND item_id IN ({marks})",
                (now, *chunk),
            )

    async def list_changes(
        self, *, limit: int = 50, before_id: int | None = None, since: datetime | None = None
    ) -> list[dict[str, Any]]:
        """The change log newest first, joined with item titles, for the Activity page."""
        conn = self._require_conn()
        conditions: list[str] = []
        params: list[Any] = []
        if since is not None:
            conditions.append("c.at >= ?")
            params.append(since.isoformat())
        if before_id is not None:
            conditions.append("c.id < ?")
            params.append(before_id)
        fence, fence_params = fenced_items_sql(self._fence, "c.item_id")
        if fence:
            conditions.append(fence.removeprefix(" AND "))
            params.extend(fence_params)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        async with conn.execute(LIST_CHANGES_SQL.format(where=where), (*params, limit)) as cur:
            return [dict(r) async for r in cur]

    async def list_changes_by_actor_since(self, since: datetime) -> dict[str, int]:
        """``{actor_prefix: number of logged changes}`` made at or after ``since``."""
        conn = self._require_conn()
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT actor_prefix, COUNT(*) AS n FROM item_changes WHERE at >= ?{fence} "
            "GROUP BY actor_prefix",
            (since.isoformat(), *fence_params),
        ) as cur:
            return {str(r["actor_prefix"]): int(r["n"]) async for r in cur}

    async def get_last_change_by_actor(self) -> dict[str, dict[str, Any]]:
        """The most recent change made by each key prefix (for the "connected agents" panel)."""
        conn = self._require_conn()
        async with conn.execute(
            "SELECT c.* FROM item_changes c JOIN ("
            "SELECT actor_prefix, MAX(id) AS mid FROM item_changes GROUP BY actor_prefix) m "
            "ON m.mid = c.id"
        ) as cur:
            return {str(r["actor_prefix"]): dict(r) async for r in cur}

    async def list_item_changes(
        self, item_id: str, *, limit: int = 50, before_id: int | None = None
    ) -> list[dict[str, Any]]:
        """Changes to one item, newest first; below ``before_id`` when given."""
        conn = self._require_conn()
        below, params = ("AND id < ? ", [before_id]) if before_id is not None else ("", [])
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with conn.execute(
            f"SELECT * FROM item_changes WHERE item_id = ?{fence} {below}ORDER BY id DESC LIMIT ?",
            (item_id, *fence_params, *params, limit),
        ) as cur:
            return [dict(r) async for r in cur]

    async def get_latest_changes_by_ids(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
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
                f"WHERE item_id IN ({placeholders}) AND op NOT LIKE 'refused:%' "
                "GROUP BY item_id) m ON m.mid = c.id",
                chunk,
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = dict(row)
        return out

    async def get_creators_by_ids(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Who created each item (from its ``add_item`` change): label and whether a key made it."""
        if not item_ids:
            return {}
        conn = self._require_conn()
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            async with conn.execute(
                "SELECT item_id, actor_label, by_agent FROM item_changes WHERE op = 'add_item' "
                f"AND item_id IN ({','.join('?' * len(chunk))})",
                chunk,
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = {
                        "actor": str(row["actor_label"]),
                        "is_agent": bool(row["by_agent"]),
                    }
        return out
