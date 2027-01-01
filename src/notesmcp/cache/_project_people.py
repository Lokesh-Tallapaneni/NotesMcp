"""The people of each project (for the assignee picker and @mentions) and the mentions index."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fenced_items_sql, in_fence
from notesmcp.core.errors import ConflictError, NotFoundError
from notesmcp.core.mentions import mentioned_ids

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
    from notesmcp.storage.contract import Database
else:
    CacheHost = object

PersonOrigin = Literal["source", "local"]


async def index_stored_mentions(db: Database) -> None:
    """Index who every cached body mentions; later writes keep the index current."""
    async with db.query("SELECT id, body FROM items WHERE body LIKE '%@%'") as cur:
        rows = [(str(r[0]), str(r[1] or "")) async for r in cur]
    await db.executemany(
        "INSERT INTO item_mentions (item_id, person_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        [(item_id, pid) for item_id, body in rows for pid in sorted(mentioned_ids(body))],
    )


@dataclass(frozen=True, slots=True)
class StoredPerson:
    """One person of a project: the id an assignee write takes, and how to show them."""

    person_id: str
    display_name: str
    detail: str | None
    native_id: str | None
    origin: PersonOrigin


async def index_mentions(db: Database, item_id: str, body: str) -> None:
    """Store who ``body`` mentions, in the block the body itself was written in."""
    await db.execute("DELETE FROM item_mentions WHERE item_id = ?", (item_id,))
    await db.executemany(
        "INSERT INTO item_mentions (item_id, person_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
        [(item_id, pid) for pid in sorted(mentioned_ids(body))],
    )


class ProjectPeopleMixin(CacheHost):
    """Read and replace a project's people; keep which people each item mentions."""

    @writes
    async def replace_source_people(self, project_id: str, people: Sequence[StoredPerson]) -> None:
        """Replace the people a source listed for the project; the owner's local rows stay."""
        db = self._db
        now = datetime.now(UTC).isoformat()
        await db.execute(
            "DELETE FROM project_people WHERE project_id = ? AND origin = 'source'", (project_id,)
        )
        await db.executemany(
            "INSERT INTO project_people (project_id, person_id, display_name, detail, native_id, "
            "origin, refreshed_at) VALUES (?, ?, ?, ?, ?, 'source', ?) "
            "ON CONFLICT (project_id, person_id) DO UPDATE SET "
            "display_name = excluded.display_name, detail = excluded.detail, "
            "native_id = excluded.native_id, origin = excluded.origin, "
            "refreshed_at = excluded.refreshed_at",
            [(project_id, p.person_id, p.display_name, p.detail, p.native_id, now) for p in people],
        )

    async def list_project_people(self, project_id: str) -> list[StoredPerson]:
        """The project's people, by name."""
        if not in_fence(self._fence, project_id):
            return []
        db = self._db
        async with db.query(
            "SELECT person_id, display_name, detail, native_id, origin FROM project_people "
            "WHERE project_id = ? ORDER BY display_name COLLATE NOCASE, person_id",
            (project_id,),
        ) as cur:
            return [
                StoredPerson(
                    person_id=str(r["person_id"]),
                    display_name=str(r["display_name"]),
                    detail=r["detail"],
                    native_id=r["native_id"],
                    origin="local" if r["origin"] == "local" else "source",
                )
                async for r in cur
            ]

    @writes
    async def add_local_person(self, project_id: str, name: str) -> StoredPerson:
        """Add a name to a local project's people; the same name in any case is a conflict."""
        db = self._db
        async with db.query(
            "SELECT 1 FROM project_people WHERE project_id = ? AND person_id = ? COLLATE NOCASE",
            (project_id, name),
        ) as cur:
            if await cur.fetchone() is not None:
                raise ConflictError(
                    f"{name!r} is already one of this project's people",
                    details={"project_id": project_id, "name": name},
                )
        await db.execute(
            "INSERT INTO project_people (project_id, person_id, display_name, origin, "
            "refreshed_at) VALUES (?, ?, ?, 'local', ?)",
            (project_id, name, name, datetime.now(UTC).isoformat()),
        )
        return StoredPerson(
            person_id=name, display_name=name, detail=None, native_id=None, origin="local"
        )

    @writes
    async def remove_local_person(self, project_id: str, person_id: str) -> None:
        """Remove a name from a local project's people; assignments that use it stay."""
        db = self._db
        changed = await db.execute(
            "DELETE FROM project_people WHERE project_id = ? AND person_id = ? "
            "AND origin = 'local'",
            (project_id, person_id),
        )
        if changed == 0:
            raise NotFoundError(f"{person_id!r} is not one of this project's people")

    async def list_all_local_people(self) -> list[dict[str, str]]:
        """Every owner-kept person of every local project, for the export."""
        db = self._db
        async with db.query(
            "SELECT project_id, person_id FROM project_people WHERE origin = 'local' "
            "ORDER BY project_id, person_id"
        ) as cur:
            return [
                {"project_id": str(r["project_id"]), "name": str(r["person_id"])} async for r in cur
            ]

    @writes
    async def replace_item_mentions(self, item_id: str, person_ids: Collection[str]) -> None:
        """Set the people an item's body mentions (an empty set clears them)."""
        db = self._db
        await db.execute("DELETE FROM item_mentions WHERE item_id = ?", (item_id,))
        await db.executemany(
            "INSERT INTO item_mentions (item_id, person_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
            [(item_id, pid) for pid in sorted(person_ids)],
        )

    async def list_items_mentioning(self, person_id: str) -> list[str]:
        """Ids of the items whose body mentions the person."""
        db = self._db
        fence, fence_params = fenced_items_sql(self._fence, "item_id")
        async with db.query(
            f"SELECT item_id FROM item_mentions WHERE person_id = ?{fence} ORDER BY item_id",
            (person_id, *fence_params),
        ) as cur:
            return [str(r["item_id"]) async for r in cur]


__all__ = ["PersonOrigin", "ProjectPeopleMixin", "StoredPerson", "index_mentions"]
