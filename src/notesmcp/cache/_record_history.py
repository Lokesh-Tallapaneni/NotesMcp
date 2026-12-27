"""Type version history, each record's change log, the records each type currently breaks, and
the rejected-write log."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import fence_sql, fenced_records_sql, in_fence
from notesmcp.core.limits import MAX_RECORD_CHANGES
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object


def _now() -> str:
    return datetime.now(UTC).isoformat()


class RecordHistoryMixin(CacheHost):
    """SQL for ``record_type_versions``, ``record_changes``, ``record_violations`` and
    ``record_failures``."""

    @writes
    async def add_record_change(
        self,
        record_id: str,
        op: str,
        *,
        actor: str,
        actor_kind: str,
        diff: Mapping[str, Any] | None,
    ) -> None:
        """Log one change to a record: in its History, which keeps only its newest
        ``MAX_RECORD_CHANGES`` entries, and in the event log automations and webhooks read."""
        db = self._db
        now, diff_json = _now(), None if diff is None else json.dumps(diff)
        await db.execute(
            "INSERT INTO record_changes (record_id, op, actor, actor_kind, diff_json, at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (record_id, op, actor, actor_kind, diff_json, now),
        )
        await db.execute(
            "INSERT INTO record_events (record_id, type_id, project_id, op, actor, actor_kind, "
            "diff_json, at) SELECT id, type_id, project_id, ?, ?, ?, ?, ? FROM records "
            "WHERE id = ?",
            (op, actor, actor_kind, diff_json, now, record_id),
        )
        await db.execute(
            "DELETE FROM record_changes WHERE record_id = ? AND id NOT IN ("
            "SELECT id FROM record_changes WHERE record_id = ? ORDER BY id DESC LIMIT ?)",
            (record_id, record_id, MAX_RECORD_CHANGES),
        )

    async def list_record_changes(
        self, record_id: str, *, limit: int, before_id: int | None = None
    ) -> list[dict[str, Any]]:
        """A record's changes, newest first, below ``before_id`` when given."""
        fence, fence_params = fence_sql(self._fence, "r.project_id")
        where = ["c.record_id = ?", *fence]
        params: list[Any] = [record_id, *fence_params]
        if before_id is not None:
            where.append("c.id < ?")
            params.append(before_id)
        sql = (
            "SELECT c.id, c.op, c.actor, c.actor_kind, c.diff_json, c.at FROM record_changes c "
            f"JOIN records r ON r.id = c.record_id WHERE {' AND '.join(where)} "
            "ORDER BY c.id DESC LIMIT ?"
        )
        async with self._db.query(sql, [*params, limit]) as cur:
            rows = []
            async for row in cur:
                data = dict(row)
                raw = data.pop("diff_json")
                data["diff"] = None if raw is None else json.loads(raw)
                rows.append(data)
        return rows

    async def list_type_versions(
        self, type_id: str, *, before: int | None = None, limit: int | None = None
    ) -> list[dict[str, Any]]:
        """Saved versions of a type, newest first: those below ``before``, at most ``limit``."""
        types, fence_params = fence_sql(self._fence, "project_id")
        fence = f" AND type_id IN (SELECT id FROM record_types WHERE {types[0]})" if types else ""
        params: list[Any] = [type_id, *fence_params]
        sql = (
            "SELECT version, summary, author, created_at FROM record_type_versions "
            f"WHERE type_id = ?{fence}"
        )
        if before is not None:
            sql += " AND version < ?"
            params.append(before)
        sql += " ORDER BY version DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        async with self._db.query(sql, params) as cur:
            return [dict(row) async for row in cur]

    async def get_type_edit_stamp(self, type_id: str) -> tuple[int, int, str | None]:
        """The type's version, its record count and their latest change: moves on any write to
        the type or its records, so an edit computed outside a block can tell it is stale."""
        async with self._db.query(
            "SELECT t.version, COUNT(r.id), MAX(r.updated_at) FROM record_types t "
            "LEFT JOIN records r ON r.type_id = t.id WHERE t.id = ? GROUP BY t.version",
            (type_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return 0, 0, None
        return int(row[0]), int(row[1]), None if row[2] is None else str(row[2])

    async def count_type_versions(self, type_id: str) -> int:
        types, fence_params = fence_sql(self._fence, "project_id")
        fence = f" AND type_id IN (SELECT id FROM record_types WHERE {types[0]})" if types else ""
        async with self._db.query(
            f"SELECT COUNT(*) FROM record_type_versions WHERE type_id = ?{fence}",
            (type_id, *fence_params),
        ) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row else 0

    @writes
    async def set_record_violations(
        self, record_id: str, type_id: str, version: int, errors: Sequence[Mapping[str, Any]] | None
    ) -> None:
        """Store what a record breaks, or clear it when it breaks nothing."""
        db = self._db
        if not errors:
            await db.execute("DELETE FROM record_violations WHERE record_id = ?", (record_id,))
            return
        await db.execute(
            "INSERT INTO record_violations (record_id, type_id, version, errors_json, detected_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(record_id) DO UPDATE SET "
            "type_id = excluded.type_id, version = excluded.version, "
            "errors_json = excluded.errors_json, detected_at = excluded.detected_at",
            (record_id, type_id, version, json.dumps(list(errors)), _now()),
        )

    @writes
    async def replace_type_violations(
        self, type_id: str, version: int, by_record: Mapping[str, Sequence[Mapping[str, Any]]]
    ) -> None:
        """Replace every stored violation of a type (after its schema changed)."""
        db = self._db
        await db.execute("DELETE FROM record_violations WHERE type_id = ?", (type_id,))
        now = _now()
        await db.executemany(
            "INSERT INTO record_violations (record_id, type_id, version, errors_json, detected_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (rid, type_id, version, json.dumps(list(errs)), now)
                for rid, errs in by_record.items()
            ],
        )

    @writes
    async def restamp_type_violations(self, type_id: str, version: int) -> None:
        """Carry a type's stored violations to ``version`` (an edit that changed no rule)."""
        await self._db.execute(
            "UPDATE record_violations SET version = ? WHERE type_id = ?", (version, type_id)
        )

    @writes
    async def stamp_validated_version(self, type_id: str, version: int) -> None:
        """Mark a type's records as checked against ``version`` (their edit time is left alone)."""
        await self._db.execute(
            "UPDATE records SET validated_version = ? WHERE type_id = ?", (version, type_id)
        )

    async def list_violations(
        self,
        type_id: str,
        *,
        rule: str | None,
        path: str | None,
        limit: int,
        after: tuple[str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Violating records of a type in record order, optionally those breaking one rule or one
        field; ``after`` is the keyset ``(record created_at, record id)`` a page continues from."""
        where, params = "v.type_id = ?", [type_id]
        fence, fence_params = fence_sql(self._fence, "r.project_id")
        if fence:
            where += f" AND {fence[0]}"
            params.extend(fence_params)
        if rule is not None:
            where += (
                " AND EXISTS (SELECT 1 FROM json_each(v.errors_json) "
                "WHERE json_extract(value, '$.rule') = ?)"
            )
            params.append(rule)
        if path is not None:
            where += (
                " AND EXISTS (SELECT 1 FROM json_each(v.errors_json) WHERE "
                "json_extract(value, '$.path') = ? OR json_extract(value, '$.path') LIKE ? "
                "OR json_extract(value, '$.path') LIKE ?)"
            )
            params.extend([path, f"{path}.%", f"{path}[%"])
        db = self._db
        join = "FROM record_violations v JOIN records r ON r.id = v.record_id"
        async with db.query(f"SELECT COUNT(*) AS n {join} WHERE {where}", params) as cur:
            total = int((await cur.fetchone())["n"])  # type: ignore[index]
        keyset = "" if after is None else " AND (r.created_at, r.id) > (?, ?)"
        sql = (
            "SELECT v.record_id AS record_id, v.version AS version, v.errors_json AS errors_json, "
            f"v.detected_at AS detected_at, r.created_at AS sort_value {join} "
            f"WHERE {where}{keyset} ORDER BY r.created_at, r.id LIMIT ?"
        )
        async with db.query(sql, [*params, *(after or ()), limit]) as cur:
            rows = []
            async for row in cur:
                data = dict(row)
                data["errors"] = json.loads(data.pop("errors_json"))
                rows.append(data)
        return rows, total

    async def get_record_violations(self, record_id: str) -> list[dict[str, Any]]:
        """What one record currently breaks (empty when it breaks nothing)."""
        fence, fence_params = fenced_records_sql(self._fence, "record_id")
        sql = f"SELECT errors_json FROM record_violations WHERE record_id = ?{fence}"
        async with self._db.query(sql, (record_id, *fence_params)) as cur:
            row = await cur.fetchone()
        errors: list[dict[str, Any]] = json.loads(row["errors_json"]) if row else []
        return errors

    async def get_violations_by_ids(
        self, record_ids: Sequence[str]
    ) -> dict[str, list[dict[str, Any]]]:
        """What each of these records breaks, for the ones that break something."""
        if not record_ids:
            return {}
        marks = ",".join("?" * len(record_ids))
        fence, fence_params = fenced_records_sql(self._fence, "record_id")
        sql = (
            "SELECT record_id, errors_json FROM record_violations "
            f"WHERE record_id IN ({marks}){fence}"
        )
        async with self._db.query(sql, (*record_ids, *fence_params)) as cur:
            return {str(row["record_id"]): json.loads(row["errors_json"]) async for row in cur}

    async def count_violations(self, project_id: str) -> dict[str, int]:
        """Violating records per type id in a project."""
        if not in_fence(self._fence, project_id):
            return {}
        sql = (
            "SELECT v.type_id AS type_id, COUNT(*) AS n FROM record_violations v "
            "JOIN records r ON r.id = v.record_id WHERE r.project_id = ? GROUP BY v.type_id"
        )
        async with self._db.query(sql, (project_id,)) as cur:
            return {str(row["type_id"]): int(row["n"]) async for row in cur}

    @writes
    async def upsert_failure(
        self,
        *,
        project_id: str,
        type_name: str,
        signature: str,
        author: str,
        actor_kind: str,
        errors_json: str,
        payload_json: str,
    ) -> None:
        """Log a rejected write; the same mistake by the same caller adds to one entry's count."""
        now = _now()
        await self._db.execute(
            "INSERT INTO record_failures (id, project_id, type_name, signature, author, "
            "actor_kind, errors_json, payload_json, first_at, last_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(project_id, type_name, signature, author) DO UPDATE SET "
            "count = record_failures.count + 1, last_at = excluded.last_at, "
            "payload_json = excluded.payload_json, errors_json = excluded.errors_json",
            (
                new_ulid(),
                project_id,
                type_name,
                signature,
                author,
                actor_kind,
                errors_json,
                payload_json,
                now,
                now,
            ),
        )

    @writes
    async def prune_failures(self, project_id: str, older_than: str, keep: int) -> None:
        """Drop entries not seen since ``older_than``, then all but the newest ``keep``."""
        db = self._db
        await db.execute(
            "DELETE FROM record_failures WHERE project_id = ? AND last_at < ?",
            (project_id, older_than),
        )
        await db.execute(
            "DELETE FROM record_failures WHERE project_id = ? AND id NOT IN ("
            "SELECT id FROM record_failures WHERE project_id = ? "
            "ORDER BY last_at DESC, id DESC LIMIT ?)",
            (project_id, project_id, keep),
        )

    @writes
    async def prune_record_failures(self, *, older_than: str, keep: int) -> None:
        """``prune_failures`` for every project: by age, then all but the newest ``keep``."""
        db = self._db
        await db.execute("DELETE FROM record_failures WHERE last_at < ?", (older_than,))
        await db.execute(
            "DELETE FROM record_failures WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() "
            "OVER (PARTITION BY project_id ORDER BY last_at DESC, id DESC) AS pos "
            "FROM record_failures) WHERE pos > ?)",
            (keep,),
        )

    async def list_failures(
        self,
        project_id: str,
        type_name: str | None,
        *,
        limit: int,
        after: tuple[str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Logged rejected writes, newest first, and the total; ``after`` is the keyset
        ``(last_at, id)`` a page continues from."""
        if not in_fence(self._fence, project_id):
            return [], 0
        where, params = "project_id = ?", [project_id]
        if type_name is not None:
            where += " AND lower(type_name) = lower(?)"
            params.append(type_name)
        db = self._db
        async with db.query(
            f"SELECT COUNT(*) AS n FROM record_failures WHERE {where}", params
        ) as cur:
            total = int((await cur.fetchone())["n"])  # type: ignore[index]
        keyset = "" if after is None else " AND (last_at, id) < (?, ?)"
        sql = (
            f"SELECT * FROM record_failures WHERE {where}{keyset} "
            "ORDER BY last_at DESC, id DESC LIMIT ?"
        )
        async with db.query(sql, [*params, *(after or ()), limit]) as cur:
            rows = []
            async for row in cur:
                data = dict(row)
                data["errors"] = json.loads(data.pop("errors_json"))
                data["payload"] = json.loads(data.pop("payload_json"))
                rows.append(data)
        return rows, total

    async def get_failure_project(self, failure_id: str) -> str | None:
        """The project a logged failure belongs to, or None when it is gone or outside the fence."""
        fence, fence_params = fence_sql(self._fence, "project_id")
        where = " AND ".join(["id = ?", *fence])
        row = await self._db.fetch_one(
            f"SELECT project_id FROM record_failures WHERE {where}", [failure_id, *fence_params]
        )
        return None if row is None else str(row["project_id"])

    @writes
    async def delete_failure(self, failure_id: str) -> bool:
        changed = await self._db.execute("DELETE FROM record_failures WHERE id = ?", (failure_id,))
        return changed > 0

    async def list_all_type_versions(self) -> list[dict[str, Any]]:
        """Every saved version of every type with its schema, oldest first (for the export)."""
        sql = (
            "SELECT type_id, version, schema_json, summary, author, created_at "
            "FROM record_type_versions ORDER BY type_id, version"
        )
        async with self._db.query(sql) as cur:
            rows = []
            async for row in cur:
                data = dict(row)
                data["schema"] = json.loads(data.pop("schema_json"))
                rows.append(data)
        return rows
