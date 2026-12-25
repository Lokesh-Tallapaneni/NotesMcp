"""Projects and tags: the catalogue items are filed under."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import (
    chunks,
    contains_pattern,
    fence_sql,
    fenced_items_sql,
    fold_function,
    in_fence,
    utc_iso,
)
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError, ValidationError
from notesmcp.core.wikilinks import normalize_title, plain_title

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


# Rows read to find a title that reads the same as a link; enough for any real name clash.
_PLAIN_TITLE_SCAN = 200


class CatalogMixin(CacheHost):
    """Project and tag rows, and the item-tag links."""

    @writes
    async def upsert_project(
        self,
        *,
        id: str,
        source: str,
        external_id: str | None,
        name: str,
        parent_id: str | None = None,
        archived: bool = False,
        created_at: datetime | None = None,
        updated_at: datetime | None = None,
    ) -> None:
        db = self._db
        now = datetime.now(UTC)
        # Same NULL-key normalisation as upsert_item: local projects with no
        # external_id store id-as-external-id so (source, external_id) is
        # always non-NULL and ON CONFLICT fires correctly on re-upsert.
        effective_external_id = external_id if external_id is not None else id
        await db.execute(
            """
            INSERT INTO projects (
              id, source, external_id, parent_id, name, archived, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, external_id) DO UPDATE SET
              name       = excluded.name,
              parent_id  = excluded.parent_id,
              archived   = excluded.archived,
              updated_at = excluded.updated_at
            """,
            (
                id,
                source,
                effective_external_id,
                parent_id,
                name,
                int(archived),
                utc_iso(created_at or now),
                utc_iso(updated_at or now),
            ),
        )

    async def get_project_by_external(
        self, *, source: str, external_id: str
    ) -> dict[str, Any] | None:
        """Indexed lookup of a single project via the UNIQUE(source, external_id) key."""
        db = self._db
        async with db.query(
            "SELECT * FROM projects WHERE source = ? AND external_id = ? LIMIT 1",
            (source, external_id),
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_project_row(self, project_id: str) -> dict[str, Any] | None:
        db = self._db
        async with db.query("SELECT * FROM projects WHERE id = ?", (project_id,)) as cur:
            async for row in cur:
                return dict(row) if in_fence(self._fence, row["id"]) else None
        return None

    async def get_project_rows_by_ids(self, ids: list[str]) -> list[dict[str, Any]]:
        """Project rows for ``ids`` (any order); unknown ids are skipped."""
        db = self._db
        rows: list[dict[str, Any]] = []
        for chunk in chunks(ids):
            async with db.query(
                f"SELECT * FROM projects WHERE id IN ({','.join('?' * len(chunk))})", chunk
            ) as cur:
                rows.extend([dict(r) async for r in cur])
        return [r for r in rows if in_fence(self._fence, r["id"])]

    async def list_project_descendants(self, ids: Sequence[str]) -> dict[str, frozenset[str]]:
        """Each of ``ids`` with its sub-projects, archived ones too; an unknown id maps to none."""
        roots = list(dict.fromkeys(ids))
        found: dict[str, set[str]] = {root: set() for root in roots}
        for part in chunks(roots):
            # Every root walked in one query, each row carrying the root it came from. UNION
            # (not UNION ALL) ends the walk on a parent cycle already in the data.
            async with self._db.query(
                "WITH RECURSIVE sub(root, id) AS ("
                f" SELECT id, id FROM projects WHERE id IN ({', '.join('?' for _ in part)}) UNION"
                " SELECT sub.root, p.id FROM projects p JOIN sub ON p.parent_id = sub.id"
                ") SELECT root, id FROM sub",
                part,
            ) as cur:
                async for row in cur:
                    found[str(row[0])].add(str(row[1]))
        return {root: frozenset(members) for root, members in found.items()}

    async def list_project_ids_by_activity(self) -> list[str]:
        """Active projects, latest item change first (no items: its own); read by index."""
        wheres, params = fence_sql(self._fence, "p.id")
        async with self._db.query(
            f"SELECT p.id FROM projects p WHERE {' AND '.join(['p.archived = 0', *wheres])} "
            "ORDER BY COALESCE((SELECT MAX(i.updated_at) FROM items i WHERE i.project_id = p.id),"
            " p.updated_at) DESC, p.id",
            params,
        ) as cur:
            return [str(r["id"]) async for r in cur]

    async def list_project_rows(self, *, source: str | None = None) -> list[dict[str, Any]]:
        db = self._db
        sql = "SELECT * FROM projects"
        params: list[Any] = []
        if source is not None:
            sql += " WHERE source = ?"
            params.append(source)
        sql += " ORDER BY name"
        async with db.query(sql, params) as cur:
            return [dict(row) async for row in cur if in_fence(self._fence, row["id"])]

    @writes
    async def upsert_tag(self, *, id: str, name: str) -> str:
        """Make sure a tag called ``name`` exists; returns its id.

        An existing tag keeps its id: rewriting it would orphan every item already linked to the
        old id, and two writers creating the same new tag at once would each link a different id.
        """
        db = self._db
        await db.execute(
            "INSERT INTO tags (id, name) VALUES (?, ?) ON CONFLICT(name) DO NOTHING",
            (id, name),
        )
        async with db.query("SELECT id FROM tags WHERE name = ?", (name,)) as cur:
            row = await cur.fetchone()
        if row is None:
            raise AdapterError(backend="cache", message=f"tag {name!r} not visible after insert")
        return str(row[0])

    async def get_tag_by_name(self, name: str) -> dict[str, Any] | None:
        db = self._db
        fence, fence_params = self._fenced_tags_sql()
        async with db.query(
            f"SELECT * FROM tags WHERE name = ?{fence}", (name, *fence_params)
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def get_tag_row(self, tag_id: str) -> dict[str, Any] | None:
        db = self._db
        fence, fence_params = self._fenced_tags_sql()
        async with db.query(
            f"SELECT * FROM tags WHERE id = ?{fence}", (tag_id, *fence_params)
        ) as cur:
            async for row in cur:
                return dict(row)
        return None

    async def count_synced_items_with_tag(self, tag_id: str) -> int:
        """Items from provider sources carrying the tag (their labels belong to the provider)."""
        db = self._db
        async with db.query(
            "SELECT COUNT(*) FROM item_tags t JOIN items i ON i.id = t.item_id "
            "WHERE t.tag_id = ? AND i.source != 'local'",
            (tag_id,),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def rename_tag(self, tag_id: str, new_name: str) -> None:
        async with self.transaction() as db:
            await db.execute("UPDATE tags SET name = ? WHERE id = ?", (new_name, tag_id))
            await db.search.reindex_tag_items(tag_id)

    @writes
    async def merge_tag(self, source_id: str, target_id: str) -> tuple[list[str], list[str]]:
        """Move every item of ``source_id`` onto ``target_id`` and delete ``source_id``.

        Answers the items that carried ``source_id`` and those of them that gained ``target_id``.
        """
        async with self.transaction() as db:
            carried = await self._tag_item_ids(source_id)
            had_target = set(await self._tag_item_ids(target_id))
            await db.execute(
                "UPDATE item_tags SET tag_id = ? WHERE tag_id = ? AND item_id NOT IN "
                "(SELECT item_id FROM item_tags WHERE tag_id = ?)",
                (target_id, source_id, target_id),
            )
            await db.execute("DELETE FROM item_tags WHERE tag_id = ?", (source_id,))
            await db.execute("DELETE FROM tags WHERE id = ?", (source_id,))
            await db.search.reindex_tag_items(target_id)
        return carried, [i for i in carried if i not in had_target]

    @writes
    async def delete_tag(self, tag_id: str) -> list[str]:
        """Remove the tag from every item; answers the items that carried it."""
        async with self.transaction() as db:
            carried = await self._tag_item_ids(tag_id)
            await db.execute("DELETE FROM item_tags WHERE tag_id = ?", (tag_id,))
            await db.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        return carried

    @writes
    async def restore_tag(
        self,
        tag_id: str,
        name: str,
        item_ids: list[str],
        *,
        taken_from: tuple[str, list[str]] | None = None,
    ) -> None:
        """Put a deleted or merged tag back with its id, on the items it was on that still exist.

        ``taken_from`` is ``(tag_id, item_ids)``: the merge target, taken off the items that only
        carried it because of the merge.
        """
        async with self.transaction() as db:
            await db.execute("INSERT INTO tags (id, name) VALUES (?, ?)", (tag_id, name))
            for start in range(0, len(item_ids), 500):
                chunk = item_ids[start : start + 500]
                await db.execute(
                    "INSERT INTO item_tags (item_id, tag_id) SELECT id, ? FROM items "
                    f"WHERE id IN ({','.join('?' * len(chunk))})",
                    (tag_id, *chunk),
                )
            if taken_from is not None:
                into_id, gained = taken_from
                for start in range(0, len(gained), 500):
                    chunk = gained[start : start + 500]
                    await db.execute(
                        "DELETE FROM item_tags WHERE tag_id = ? "
                        f"AND item_id IN ({','.join('?' * len(chunk))})",
                        (into_id, *chunk),
                    )
            await db.search.reindex_tag_items(tag_id)

    async def _tag_item_ids(self, tag_id: str) -> list[str]:
        async with self._db.query(
            "SELECT item_id FROM item_tags WHERE tag_id = ? ORDER BY item_id", (tag_id,)
        ) as cur:
            return [str(row["item_id"]) async for row in cur]

    def _fenced_tags_sql(self) -> tuple[str, list[Any]]:
        """`` AND ...`` keeping to tags that an item inside the fence carries."""
        items, params = fenced_items_sql(self._fence, "item_id")
        if not items:
            return "", []
        return f" AND id IN (SELECT tag_id FROM item_tags WHERE TRUE{items})", params

    async def list_tag_rows(self) -> list[dict[str, Any]]:
        db = self._db
        fence, fence_params = self._fenced_tags_sql()
        async with db.query(
            f"SELECT * FROM tags WHERE TRUE{fence} ORDER BY name", fence_params
        ) as cur:
            return [dict(row) async for row in cur]

    async def get_item_tag_ids(self, item_id: str) -> list[str]:
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with db.query(
            f"SELECT tag_id FROM item_tags WHERE item_id = ?{fence}", [item_id, *fence_params]
        ) as cur:
            return [row["tag_id"] async for row in cur]

    async def get_tag_ids_for_items(self, item_ids: list[str]) -> dict[str, frozenset[str]]:
        """Return ``{item_id: tag_ids}`` for the given items; items without tags are omitted."""
        if not item_ids:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        grouped: dict[str, set[str]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                f"SELECT item_id, tag_id FROM item_tags WHERE item_id IN ({placeholders}){fence}",
                [*chunk, *fence_params],
            ) as cur:
                async for row in cur:
                    grouped.setdefault(str(row["item_id"]), set()).add(str(row["tag_id"]))
        return {k: frozenset(v) for k, v in grouped.items()}

    async def get_tag_names_for_items(self, item_ids: list[str]) -> dict[str, list[str]]:
        """``{item_id: sorted tag names}`` for the given items; items without tags are omitted."""
        if not item_ids:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "it.item_id")
        grouped: dict[str, list[str]] = {}
        for start in range(0, len(item_ids), 500):
            chunk = item_ids[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                "SELECT it.item_id, t.name FROM item_tags it JOIN tags t ON t.id = it.tag_id "
                f"WHERE it.item_id IN ({placeholders}){fence} "
                "ORDER BY t.name",
                [*chunk, *fence_params],
            ) as cur:
                async for row in cur:
                    grouped.setdefault(str(row["item_id"]), []).append(str(row["name"]))
        return grouped

    async def find_item_ids_by_number(self, numbers: list[int]) -> dict[int, str]:
        """Map each item number (#123) to its live item's id; a missing or fenced one is absent."""
        if not numbers:
            return {}
        fence, fence_params = fenced_items_sql(self._fence, "id")
        wanted, found = sorted(set(numbers)), {}
        for part in (wanted[i : i + 500] for i in range(0, len(wanted), 500)):
            async with self._db.query(
                "SELECT n.number, n.item_id FROM item_numbers n JOIN items ON items.id = n.item_id "
                f"WHERE items.archived = 0 AND n.number IN ({','.join('?' * len(part))}){fence}",
                (*part, *fence_params),
            ) as cur:
                found.update({int(row["number"]): str(row["item_id"]) async for row in cur})
        return found

    async def find_item_ids_by_title(self, titles: list[str]) -> dict[str, list[str]]:
        """Map each title to the ids of live (non-archived, non-placeholder) items titled so.

        Matching is case-insensitive; keys are the lower-cased stored titles. A title no stored
        title matches is also looked up as titles read (``plain_title``), keyed by the asked
        title: pickers insert ``[[Roadmap]]`` for an item stored as ``**Roadmap**``.
        """
        if not titles:
            return {}
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "id")
        found: dict[str, list[str]] = {}
        for start in range(0, len(titles), 500):
            chunk = titles[start : start + 500]
            placeholders = ",".join("?" * len(chunk))
            async with db.query(
                "SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0 "
                f"AND title COLLATE NOCASE IN ({placeholders}){fence} ORDER BY created_at",
                (*chunk, *fence_params),
            ) as cur:
                async for row in cur:
                    found.setdefault(str(row["title"]).casefold(), []).append(str(row["id"]))
        for title in titles:
            if title.casefold() in found:
                continue
            if ids := await self._ids_by_plain_title(title, fence, fence_params):
                found[title.casefold()] = ids
        return found

    async def _ids_by_plain_title(
        self, title: str, fence: str, fence_params: Sequence[Any]
    ) -> list[str]:
        """Items whose title reads as ``title`` without markup; its words narrow the scan."""
        wanted = normalize_title(title)
        words = wanted.split()
        if not words:
            return []
        fold = fold_function(wanted)
        likes = " AND ".join(f"{fold}(title) LIKE ? ESCAPE '!'" for _ in words)
        ids: list[str] = []
        async with self._db.query(
            f"SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0 AND {likes}"
            f"{fence} ORDER BY created_at LIMIT {_PLAIN_TITLE_SCAN}",
            (*(contains_pattern(w) for w in words), *fence_params),
        ) as cur:
            async for row in cur:
                if normalize_title(plain_title(str(row["title"]))) == wanted:
                    ids.append(str(row["id"]))
        return ids

    @writes
    async def add_item_tag(self, *, item_id: str, tag_id: str) -> None:
        db = self._db
        await db.execute(
            "INSERT INTO item_tags (item_id, tag_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            (item_id, tag_id),
        )

    @writes
    async def reconcile_provider_tags(self, *, item_id: str, tag_ids: set[str]) -> None:
        """Make ``tag_ids`` the tags the item's source owns; tags the user added are kept.

        A listed tag becomes source-owned even if the user linked it first, because it now mirrors
        a provider label; a source-owned tag the provider no longer lists is unlinked. The swap is
        all or nothing: an unknown tag id raises ``ConflictError`` and leaves the old set.
        Only the difference is written (each link write rebuilds the item's search row), so an
        unchanged set writes nothing.
        """
        try:
            async with self.transaction() as db:
                async with db.query("SELECT source FROM items WHERE id = ?", (item_id,)) as cur:
                    row = await cur.fetchone()
                if row is None:
                    raise NotFoundError(f"unknown item: {item_id}")
                origin = str(row["source"])
                async with db.query(
                    "SELECT tag_id, origin FROM item_tags WHERE item_id = ?", (item_id,)
                ) as cur:
                    linked = {str(r["tag_id"]): r["origin"] async for r in cur}
                for tag_id in sorted(tag_ids - linked.keys()):
                    await db.execute(
                        "INSERT INTO item_tags (item_id, tag_id, origin) VALUES (?, ?, ?)",
                        (item_id, tag_id, origin),
                    )
                for tag_id in sorted(t for t in tag_ids & linked.keys() if linked[t] != origin):
                    await db.execute(
                        "UPDATE item_tags SET origin = ? WHERE item_id = ? AND tag_id = ?",
                        (origin, item_id, tag_id),
                    )
                for tag_id in sorted(
                    t for t, o in linked.items() if o == origin and t not in tag_ids
                ):
                    await db.execute(
                        "DELETE FROM item_tags WHERE item_id = ? AND tag_id = ?", (item_id, tag_id)
                    )
        except ValidationError as e:
            raise ConflictError(f"a tag given for item {item_id} does not exist") from e

    @writes
    async def remove_item_tag(self, *, item_id: str, tag_id: str) -> None:
        db = self._db
        await db.execute(
            "DELETE FROM item_tags WHERE item_id = ? AND tag_id = ?",
            (item_id, tag_id),
        )
