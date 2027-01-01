"""Dependencies, cross-links and the parent hierarchy."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._item_numbers import NUMBER, number_item
from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fenced_items_sql
from notesmcp.cache._wikilinks import connect_wikilinks, title_keys
from notesmcp.core.errors import CycleError, ValidationError
from notesmcp.core.models import LinkType

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)


class RelationshipsMixin(CacheHost):
    """Dependencies, cross-links and the parent hierarchy."""

    if TYPE_CHECKING:

        async def get_item_by_external(
            self, *, source: str, external_id: str
        ) -> dict[str, Any] | None: ...

    async def is_self_or_ancestor(self, *, candidate_id: str, item_id: str) -> bool:
        """Whether ``candidate_id`` is ``item_id`` or one of its parents, in one query."""
        db = self._db
        # UNION (not UNION ALL) ends the walk on a cycle already in the data.
        async with db.query(
            "WITH RECURSIVE chain(id) AS ("
            " SELECT ? UNION"
            " SELECT i.parent_item_id FROM items i JOIN chain c ON i.id = c.id"
            " WHERE i.parent_item_id IS NOT NULL"
            ") SELECT 1 FROM chain WHERE id = ? LIMIT 1",
            (item_id, candidate_id),
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def add_dependency(
        self, *, blocker_id: str, blocked_id: str, origin: str = "user"
    ) -> bool:
        """Record the edge; True if it is new, False if it was already there."""
        if blocker_id == blocked_id:
            raise CycleError("item cannot block itself")
        if await self.has_dep_cycle(blocker_id=blocker_id, blocked_id=blocked_id):
            raise CycleError(f"dependency {blocker_id}->{blocked_id} would create cycle")
        db = self._db
        changed = await db.execute(
            "INSERT INTO dependencies (blocker_id, blocked_id, origin) VALUES (?, ?, ?) "
            "ON CONFLICT DO NOTHING",
            (blocker_id, blocked_id, origin),
        )
        return changed > 0

    async def has_dep_cycle(self, *, blocker_id: str, blocked_id: str) -> bool:
        """True if adding `blocker_id -> blocked_id` would close a cycle: ``blocker_id`` is
        ``blocked_id`` or something it already blocks, found in one query (the primary key
        ``(blocker_id, blocked_id)`` serves each step), as ``is_self_or_ancestor`` walks parents."""
        # UNION (not UNION ALL) ends the walk on a cycle already in the data.
        async with self._db.query(
            "WITH RECURSIVE down(id) AS ("
            " SELECT ? UNION"
            " SELECT d.blocked_id FROM dependencies d JOIN down ON d.blocker_id = down.id"
            ") SELECT 1 FROM down WHERE id = ? LIMIT 1",
            (blocked_id, blocker_id),
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def remove_dependency(self, *, blocker_id: str, blocked_id: str) -> bool:
        """Drop the edge; True if there was one to drop."""
        db = self._db
        changed = await db.execute(
            "DELETE FROM dependencies WHERE blocker_id = ? AND blocked_id = ?",
            (blocker_id, blocked_id),
        )
        return changed > 0

    async def list_blockers(self, *, item_id: str) -> list[str]:
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "blocker_id")
        async with db.query(
            f"SELECT blocker_id FROM dependencies WHERE blocked_id = ?{fence}",
            (item_id, *fence_params),
        ) as cur:
            return [row["blocker_id"] async for row in cur]

    async def list_blocked_by(self, *, item_id: str) -> list[str]:
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "blocked_id")
        async with db.query(
            f"SELECT blocked_id FROM dependencies WHERE blocker_id = ?{fence}",
            (item_id, *fence_params),
        ) as cur:
            return [row["blocked_id"] async for row in cur]

    @writes
    async def add_link(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType,
        now: datetime,
        origin: str = "user",
    ) -> bool:
        """Insert a link; True when a row was added or became the user's. Idempotent on duplicates.

        A link made on purpose (origin ``user``) takes over an existing automatic one for the
        same pair, so a later body edit that drops the ``[[wiki link]]`` does not delete it.
        """
        if from_item_id == to_item_id:
            raise ValidationError(field="to_item_id", reason="cannot link an item to itself")
        db = self._db
        # The update only runs when it changes the origin, so an unchanged link counts no row.
        changed = await db.execute(
            "INSERT INTO item_links "
            "(from_item_id, to_item_id, link_type, created_at, origin) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(from_item_id, to_item_id, link_type) "
            "DO UPDATE SET origin = excluded.origin "
            "WHERE excluded.origin = 'user' AND item_links.origin <> 'user'",
            (from_item_id, to_item_id, link_type.value, now.isoformat(), origin),
        )
        return changed > 0

    @writes
    async def remove_link(
        self,
        *,
        from_item_id: str,
        to_item_id: str,
        link_type: LinkType,
    ) -> bool:
        """Returns True if a row was deleted, False if no match."""
        db = self._db
        changed = await db.execute(
            "DELETE FROM item_links WHERE from_item_id = ? AND to_item_id = ? AND link_type = ?",
            (from_item_id, to_item_id, link_type.value),
        )
        return changed > 0

    async def list_links_from(self, item_id: str) -> list[dict[str, str]]:
        """All outgoing links from item_id."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "to_item_id")
        async with db.query(
            "SELECT to_item_id, link_type, created_at "
            f"FROM item_links WHERE from_item_id = ?{fence} "
            "ORDER BY created_at ASC",
            (item_id, *fence_params),
        ) as cur:
            return [dict(row) async for row in cur]

    async def list_links_to(self, item_id: str) -> list[dict[str, str]]:
        """All incoming links to item_id."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "from_item_id")
        async with db.query(
            "SELECT from_item_id, link_type, created_at "
            f"FROM item_links WHERE to_item_id = ?{fence} "
            "ORDER BY created_at ASC",
            (item_id, *fence_params),
        ) as cur:
            return [dict(row) async for row in cur]

    # --- hierarchy, provider-owned edges, placeholders -----------------------

    @writes
    async def set_item_parent(self, *, item_id: str, parent_id: str | None) -> bool:
        """Point ``item_id`` at ``parent_id`` (None clears it); False when it already was.

        Callers validate cycles.
        """
        db = self._db
        changed = await db.execute(
            "UPDATE items SET parent_item_id = ? "
            "WHERE id = ? AND parent_item_id IS DISTINCT FROM ?",
            (parent_id, item_id, parent_id),
        )
        return changed > 0

    async def list_child_rows(self, parent_id: str) -> list[dict[str, Any]]:
        """Direct children of ``parent_id``, placeholders included."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "id")
        async with db.query(
            f"SELECT * FROM items WHERE parent_item_id = ?{fence} ORDER BY created_at ASC",
            (parent_id, *fence_params),
        ) as cur:
            return [dict(row) async for row in cur]

    @writes
    async def ensure_placeholder(
        self,
        *,
        id: str,
        source: str,
        external_id: str,
        title: str,
        external_url: str | None,
    ) -> str:
        """Return the id of ``(source, external_id)``, creating a placeholder row if unsynced."""
        existing = await self.get_item_by_external(source=source, external_id=external_id)
        if existing is not None:
            return str(existing["id"])
        db = self._db
        now = datetime.now(UTC).isoformat()
        await db.execute(
            "INSERT INTO items (id, source, external_id, external_url, title, body, is_task, "
            "done, assigned_to_me, archived, created_at, updated_at, is_placeholder) "
            "VALUES (?, ?, ?, ?, ?, '', 0, 0, 0, 0, ?, ?, 1)",
            (id, source, external_id, external_url, title, now, now),
        )
        await number_item(db, id)
        return id

    @writes
    async def replace_origin_dependencies(
        self,
        *,
        item_id: str,
        blocker_ids: frozenset[str] | None,
        blocked_ids: frozenset[str] | None,
        origin: str,
    ) -> None:
        """Replace the dependency edges around ``item_id`` that ``origin`` owns.

        ``None`` for a side means the payload did not say, so that side is left untouched.
        Edges with a different origin (notably ``user``) are never touched. An edge that would
        close a cycle is skipped and logged rather than failing the sync.
        """
        async with self.transaction() as db:
            if blocker_ids is not None:
                await db.execute(
                    "DELETE FROM dependencies WHERE origin = ? AND blocked_id = ?",
                    (origin, item_id),
                )
            if blocked_ids is not None:
                await db.execute(
                    "DELETE FROM dependencies WHERE origin = ? AND blocker_id = ?",
                    (origin, item_id),
                )
            edges = [(b, item_id) for b in blocker_ids or ()] + [
                (item_id, b) for b in blocked_ids or ()
            ]
            for blocker_id, blocked_id in edges:
                try:
                    await self.add_dependency(
                        blocker_id=blocker_id, blocked_id=blocked_id, origin=origin
                    )
                except CycleError:
                    logger.warning(
                        "provider_dependency_skipped_cycle",
                        extra={
                            "blocker_id": blocker_id,
                            "blocked_id": blocked_id,
                            "origin": origin,
                        },
                    )

    @writes
    async def replace_origin_links(
        self,
        *,
        from_item_id: str,
        links: frozenset[tuple[str, LinkType]],
        origin: str,
        now: datetime,
    ) -> None:
        """Replace the outgoing links of ``from_item_id`` that ``origin`` owns."""
        async with self.transaction() as db:
            await db.execute(
                "DELETE FROM item_links WHERE origin = ? AND from_item_id = ?",
                (origin, from_item_id),
            )
            for to_id, link_type in links:
                if to_id != from_item_id:
                    await self.add_link(
                        from_item_id=from_item_id,
                        to_item_id=to_id,
                        link_type=link_type,
                        now=now,
                        origin=origin,
                    )

    @writes
    async def connect_item_wikilinks(
        self, item_id: str, matches: Mapping[str, str], now: datetime
    ) -> None:
        """Connect an item's ``[[Title]]`` links; ``matches`` is title key to item id."""
        async with self.transaction() as db:
            await connect_wikilinks(db, item_id, matches, now)

    async def list_wikilink_targets(self, item_id: str) -> dict[str, dict[str, str]]:
        """The live item each ``[[Title]]`` link of ``item_id`` is connected to, by title key."""
        fence, fence_params = fenced_items_sql(self._fence, "w.from_item_id", "w.to_item_id")
        async with self._db.query(
            "SELECT w.title_key, i.id, i.title FROM item_wikilinks w JOIN items i "
            f"ON i.id = w.to_item_id WHERE w.from_item_id = ? AND i.archived = 0{fence}",
            (item_id, *fence_params),
        ) as cur:
            return {
                str(r["title_key"]): {"id": str(r["id"]), "title": str(r["title"])}
                async for r in cur
            }

    async def list_titles_linked_as(self, title: str, *, besides: str) -> list[str]:
        """Titles of the other live items that links written as ``[[title]]`` are connected to."""
        keys = sorted(title_keys(title))
        if not keys:
            return []
        fence, fence_params = fenced_items_sql(self._fence, "w.from_item_id", "w.to_item_id")
        async with self._db.query(
            "SELECT DISTINCT i.title FROM item_wikilinks w JOIN items i ON i.id = w.to_item_id "
            f"WHERE w.title_key IN ({','.join('?' * len(keys))}) AND i.id <> ? "
            f"AND i.archived = 0{fence} ORDER BY i.title",
            (*keys, besides, *fence_params),
        ) as cur:
            return [str(r["title"]) async for r in cur]

    async def list_all_links(self) -> list[dict[str, Any]]:
        """Every cross-link with its type, origin and time (for the export)."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "from_item_id", "to_item_id")
        async with db.query(
            "SELECT from_item_id, to_item_id, link_type, origin, created_at FROM item_links "
            f"WHERE TRUE{fence} ORDER BY created_at, from_item_id, to_item_id",
            fence_params,
        ) as cur:
            return [dict(r) async for r in cur]

    async def list_all_old_titles(self) -> list[dict[str, Any]]:
        """Every title an item had before it was renamed (for the export)."""
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with self._db.query(
            f"SELECT DISTINCT item_id, title FROM item_title_aliases WHERE TRUE{fence} "
            "ORDER BY item_id, title",
            fence_params,
        ) as cur:
            return [dict(r) async for r in cur]

    async def list_link_pairs(self) -> list[tuple[str, str]]:
        """Every ``(from_item_id, to_item_id)`` cross-link, any type."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "from_item_id", "to_item_id")
        async with db.query(
            f"SELECT from_item_id, to_item_id FROM item_links WHERE TRUE{fence}", fence_params
        ) as cur:
            return [(str(r["from_item_id"]), str(r["to_item_id"])) async for r in cur]

    async def get_change_stamp(self) -> int:
        """A number that moves only when the graph's inputs change: item columns it reads, edges.

        Kept by triggers in the database (see migration 0035), so a write from another connection
        or process moves it too, and unrelated writes (a key's last use, a plan) do not.
        """
        db = self._db
        async with db.query("SELECT n FROM graph_version WHERE id = 1") as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    async def list_relationship_rows(
        self,
    ) -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
        """Every non-archived item row (placeholders included) and every dependency edge."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "id")
        async with db.query(
            "SELECT id, source, external_id, external_url, title, done, due_at, archived, "
            f"parent_item_id, is_placeholder, is_task, project_id, {NUMBER} FROM items "
            f"WHERE archived = 0{fence}",
            fence_params,
        ) as cur:
            items = [dict(row) async for row in cur]
        edge_fence, edge_params = fenced_items_sql(self._fence, "blocker_id", "blocked_id")
        async with db.query(
            f"SELECT blocker_id, blocked_id FROM dependencies WHERE TRUE{edge_fence}", edge_params
        ) as cur:
            edges = [(str(row["blocker_id"]), str(row["blocked_id"])) async for row in cur]
        return items, edges
