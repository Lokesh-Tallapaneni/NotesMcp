"""The item change log with its review queue."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks, fenced_items_sql, utc_iso
from notesmcp.core.change_log import ops_of_kind
from notesmcp.core.sync_changes import SOURCE_ACTOR_PREFIX

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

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
    """The item change log with its review queue."""

    _change_listener: Callable[[dict[str, Any]], None] | None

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
        accepted: bool = False,
    ) -> int:
        """Append one row to the change log and answer its id (the ``prune_change_log`` job drops
        old ones).

        A reviewable change folds into the item's newest row when that one is still pending and
        from the same request and key (one ``update_item``, one entry to review). ``accepted``
        logs it already accepted, always its own row (the request id is the client's).
        """
        db = self._db
        now = datetime.now(UTC)
        if diff and request_id and not accepted and not op.startswith("refused:"):
            async with db.query(
                "SELECT id, diff FROM item_changes WHERE item_id = ? AND request_id = ? AND "
                "actor_prefix = ? AND reviewed_at IS NULL AND diff IS NOT NULL AND id = "
                "(SELECT MAX(id) FROM item_changes WHERE item_id = ?)",
                (item_id, request_id, actor_prefix, item_id),
            ) as cur:
                earlier = await cur.fetchone()
            if earlier is not None:
                merged: dict[str, Any] = json.loads(earlier["diff"])
                for field, (before, after) in diff.items():
                    merged[field] = [merged[field][0] if field in merged else before, after]
                kept = {k: v for k, v in merged.items() if v[0] != v[1]}
                await db.execute(
                    "UPDATE item_changes SET diff = ?, at = ? WHERE id = ?",
                    (json.dumps(kept) if kept else None, now.isoformat(), earlier["id"]),
                )
                await self._announce_change(item_id, op, actor_label, by_agent)
                return int(earlier["id"])
        await db.execute(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff, by_agent, "
            "reviewed_at, review_state) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                item_id,
                op,
                actor_prefix,
                actor_label,
                request_id,
                now.isoformat(),
                json.dumps(diff) if diff else None,
                int(by_agent),
                now.isoformat() if accepted else None,
                "accepted" if accepted else None,
            ),
        )
        # Under the write lock, so the newest row for this item is the one just written.
        async with db.query(
            "SELECT MAX(id) AS id FROM item_changes WHERE item_id = ?", (item_id,)
        ) as cur:
            row = await cur.fetchone()
        await self._announce_change(item_id, op, actor_label, by_agent)
        return int(row["id"]) if row else 0

    @writes
    async def record_changes(
        self,
        *,
        actor_prefix: str,
        actor_label: str,
        changes: list[tuple[str, str, dict[str, Any] | None]],
        request_id: str | None = None,
        by_agent: bool = False,
    ) -> None:
        """Log many changes, as ``(item_id, op, diff)``, by one actor in one statement; no live
        event per row (the caller tells open pages once, when it has finished)."""
        if not changes:
            return
        at = datetime.now(UTC).isoformat()
        await self._db.executemany(
            "INSERT INTO item_changes "
            "(item_id, op, actor_prefix, actor_label, request_id, at, diff, by_agent) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    item_id,
                    op,
                    actor_prefix,
                    actor_label,
                    request_id,
                    at,
                    json.dumps(diff) if diff else None,
                    int(by_agent),
                )
                for item_id, op, diff in changes
            ],
        )

    @writes
    async def prune_change_log(self, now: datetime | None = None) -> None:
        """Drop change entries older than 90 days (at startup and as a scheduled job), but keep a
        change waiting in Review, a kept agent change newer than one (Undo's guard), each item's
        ``add_item`` (its "created by") and every entry a webhook has not read yet."""
        cutoff = (now or datetime.now(UTC)) - timedelta(days=90)
        await self._db.execute(
            "DELETE FROM item_changes WHERE at < ? AND op <> 'add_item' "
            f"AND NOT (reviewed_at IS NULL AND diff IS NOT NULL AND by_agent = 1 AND {_NOT_TAG}) "
            "AND NOT (COALESCE(review_state, '') = 'accepted' AND by_agent = 1 AND EXISTS ("
            "SELECT 1 FROM item_changes p WHERE p.item_id = item_changes.item_id AND p.id < "
            "item_changes.id AND p.reviewed_at IS NULL AND p.diff IS NOT NULL AND p.by_agent = 1)) "
            # A webhook, on or off, has not read past its cursor yet: keep what it will send.
            "AND NOT EXISTS (SELECT 1 FROM webhooks w WHERE w.cursor < item_changes.id)",
            (utc_iso(cutoff),),
        )

    @writes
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
            db = self._db
            async with db.query("SELECT 1 FROM items WHERE id = ?", (item_id,)) as cur:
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

    async def _announce_change(
        self, item_id: str, op: str, actor_label: str, by_agent: bool
    ) -> None:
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
        await self.defer_until_commit(lambda: _notify(listener, event))

    @writes
    async def accept_unreviewed_changes(self, *, limit: int, up_to_id: int | None = None) -> int:
        """Accept the newest ``limit`` unreviewed agent changes at once, none newer than
        ``up_to_id`` when given; returns how many."""
        db = self._db
        upto, upto_params = (" AND id <= ?", [up_to_id]) if up_to_id is not None else ("", [])
        changed = await db.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = 'accepted' WHERE id IN ("
            "SELECT id FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND by_agent = 1 AND {_NOT_TAG}{upto} ORDER BY id DESC LIMIT ?)",
            (datetime.now(UTC).isoformat(), *upto_params, limit),
        )
        return changed

    async def has_agent_changes(self) -> bool:
        """Whether an agent ever changed an item, reviewed or not."""
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        sql = f"SELECT 1 FROM item_changes WHERE by_agent = 1 AND diff IS NOT NULL{fence} LIMIT 1"
        async with self._db.query(sql, fence_params) as cur:
            return await cur.fetchone() is not None

    async def count_unreviewed_changes(self) -> int:
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with db.query(
            "SELECT COUNT(*) FROM item_changes WHERE reviewed_at IS NULL AND diff IS NOT NULL "
            f"AND by_agent = 1 AND {_NOT_TAG}{fence}",
            fence_params,
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def count_unreviewed_completions(self, since: datetime) -> int:
        """Tasks an agent completed since ``since`` that are still done and not yet reviewed."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "c.item_id")
        async with db.query(
            "SELECT COUNT(DISTINCT c.item_id) FROM item_changes c JOIN items i ON i.id = c.item_id "
            "WHERE c.reviewed_at IS NULL AND c.by_agent = 1 AND c.op = 'mark_done' "
            f"AND i.done = 1 AND i.done_at >= ?{fence}",
            (utc_iso(since), *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def get_change(self, change_id: int) -> dict[str, Any] | None:
        """One change; ``superseded`` when a later agent change on its item was kept."""
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with self._db.query(
            "SELECT *, EXISTS (SELECT 1 FROM item_changes l WHERE l.item_id = c.item_id AND "
            "l.id > c.id AND l.by_agent = 1 AND l.review_state = 'accepted') AS superseded "
            f"FROM item_changes c WHERE id = ?{fence}",
            (change_id, *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    @writes
    async def mark_change_reviewed(self, change_id: int, state: str) -> bool:
        """Record a review outcome (``accepted`` or ``reverted``); False if already reviewed."""
        db = self._db
        changed = await db.execute(
            "UPDATE item_changes SET reviewed_at = ?, review_state = ? "
            "WHERE id = ? AND reviewed_at IS NULL",
            (datetime.now(UTC).isoformat(), state, change_id),
        )
        return changed > 0

    @writes
    async def mark_change_unreviewed(self, change_id: int, state: str) -> bool:
        """Return a reviewed change to Review; False unless its review still says ``state``."""
        db = self._db
        changed = await db.execute(
            "UPDATE item_changes SET reviewed_at = NULL, review_state = NULL "
            "WHERE id = ? AND review_state = ?",
            (change_id, state),
        )
        return changed > 0

    @writes
    async def dismiss_changes_for_items(self, item_ids: list[str]) -> None:
        """Close the review of changes to items that no longer exist (there is nothing to keep)."""
        if not item_ids:
            return
        db = self._db
        now = datetime.now(UTC).isoformat()
        for chunk in chunks(item_ids):
            marks = ",".join("?" * len(chunk))
            await db.execute(
                "UPDATE item_changes SET reviewed_at = ?, review_state = 'dismissed' "
                f"WHERE reviewed_at IS NULL AND item_id IN ({marks})",
                (now, *chunk),
            )

    async def list_changes(
        self,
        *,
        limit: int = 50,
        before_id: int | None = None,
        since: datetime | None = None,
        item_id: str | None = None,
        pending_review: bool = False,
        by_agent: bool | None = None,
        op: str | None = None,
        kind: str | None = None,
    ) -> list[dict[str, Any]]:
        """The change log newest first, joined with item titles: below ``before_id``, at or after
        ``since``, for one ``item_id``, or only agent changes nobody has reviewed yet; narrowed to
        agents or people (``by_agent``), one ``op``, or one ``kind`` (``CHANGE_KINDS``)."""
        db = self._db
        conditions: list[str] = []
        params: list[Any] = []
        if item_id is not None:
            conditions.append("c.item_id = ?")
            params.append(item_id)
        if pending_review:
            conditions.append(
                f"c.reviewed_at IS NULL AND c.diff IS NOT NULL AND c.by_agent = 1 AND c.{_NOT_TAG}"
            )
        if by_agent is not None:
            conditions.append("c.by_agent = ?")
            params.append(1 if by_agent else 0)
        if op is not None:
            conditions.append("c.op = ?")
            params.append(op)
        if kind == "refused":
            conditions.append("c.op LIKE 'refused:%'")
        elif kind is not None:
            ops, held = ops_of_kind(kind)
            conditions.append(f"c.op {'' if held else 'NOT '}IN ({','.join('?' * len(ops))})")
            params.extend(ops)
            if not held:
                conditions.append("c.op NOT LIKE 'refused:%'")
        if since is not None:
            conditions.append("c.at >= ?")
            params.append(utc_iso(since))
        if before_id is not None:
            conditions.append("c.id < ?")
            params.append(before_id)
        fence, fence_params = fenced_items_sql(self._fence, "c.item_id")
        if fence:
            conditions.append(fence.removeprefix(" AND "))
            params.extend(fence_params)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        async with db.query(LIST_CHANGES_SQL.format(where=where), (*params, limit)) as cur:
            return [dict(r) async for r in cur]

    async def count_changes_by_who_since(self, since: datetime) -> dict[str, int]:
        """Changes logged at or after ``since``: by agents and by people here (a source's own sync
        is neither), and where the agents' reviewable ones stand. Refused writes are not changes."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        reviewable = "by_agent = 1 AND diff IS NOT NULL"
        async with db.query(
            "SELECT "
            "COALESCE(SUM(CASE WHEN by_agent = 1 THEN 1 ELSE 0 END), 0) AS agents, "
            "COALESCE(SUM(CASE WHEN by_agent = 0 AND actor_prefix NOT LIKE ? THEN 1 ELSE 0 END), 0)"
            " AS you, "
            f"COALESCE(SUM(CASE WHEN {reviewable} AND reviewed_at IS NOT NULL "
            "AND review_state = 'accepted' THEN 1 ELSE 0 END), 0) AS kept, "
            f"COALESCE(SUM(CASE WHEN {reviewable} AND reviewed_at IS NULL THEN 1 ELSE 0 END), 0)"
            " AS waiting, "
            f"COALESCE(SUM(CASE WHEN {reviewable} AND reviewed_at IS NOT NULL "
            "AND review_state = 'reverted' THEN 1 ELSE 0 END), 0) AS undone "
            f"FROM item_changes WHERE at >= ? AND op NOT LIKE 'refused:%'{fence}",
            (f"{SOURCE_ACTOR_PREFIX}%", utc_iso(since), *fence_params),
        ) as cur:
            row = await cur.fetchone()
        keys = ("agents", "you", "kept", "waiting", "undone")
        return {key: int(row[key]) if row else 0 for key in keys}

    async def list_changes_by_actor_since(self, since: datetime) -> dict[str, int]:
        """``{actor_prefix: number of logged changes}`` made at or after ``since``."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with db.query(
            f"SELECT actor_prefix, COUNT(*) AS n FROM item_changes WHERE at >= ?{fence} "
            "GROUP BY actor_prefix",
            (utc_iso(since), *fence_params),
        ) as cur:
            return {str(r["actor_prefix"]): int(r["n"]) async for r in cur}

    async def get_last_change_by_actor(self) -> dict[str, dict[str, Any]]:
        """The most recent change made by each key prefix (for the "connected agents" panel)."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with db.query(
            "SELECT c.* FROM item_changes c JOIN ("
            f"SELECT actor_prefix, MAX(id) AS mid FROM item_changes WHERE TRUE{fence} "
            "GROUP BY actor_prefix) m ON m.mid = c.id",
            fence_params,
        ) as cur:
            return {str(r["actor_prefix"]): dict(r) async for r in cur}

    async def get_latest_changes_by_ids(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
        """The most recent change per item, for list views that show who touched what."""
        if not item_ids:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                "SELECT c.* FROM item_changes c JOIN ("
                "SELECT item_id, MAX(id) AS mid FROM item_changes "
                f"WHERE item_id IN ({placeholders}) AND op NOT LIKE 'refused:%'{fence} "
                "GROUP BY item_id) m ON m.mid = c.id",
                [*chunk, *fence_params],
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = dict(row)
        return out

    async def get_creators_by_ids(self, item_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Who created each item (from its ``add_item`` change): label and whether a key made it."""
        if not item_ids:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            async with db.query(
                "SELECT item_id, actor_label, by_agent FROM item_changes WHERE op = 'add_item' "
                f"AND item_id IN ({','.join('?' * len(chunk))}){fence}",
                [*chunk, *fence_params],
            ) as cur:
                async for row in cur:
                    out[str(row["item_id"])] = {
                        "actor": str(row["actor_label"]),
                        "is_agent": bool(row["by_agent"]),
                    }
        return out
