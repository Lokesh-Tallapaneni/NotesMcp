"""Record types, records, their references and links to items (local to this server)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import aiosqlite

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks
from notesmcp.core.errors import AdapterError, ConflictError, ValidationError
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_COMPARE = {"eq": "=", "ne": "!=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _path(field: str) -> str:
    """The JSON path of a top-level field, bound as a parameter so the name is never SQL.

    SQLite's JSON paths cannot escape a quote inside a quoted key, so such a name is refused.
    """
    if '"' in field:
        raise ValidationError(field="field", reason=f"field name {field!r} cannot hold a quote")
    return '$."' + field + '"'


def _type_row(row: aiosqlite.Row) -> dict[str, Any]:
    data = dict(row)
    data["schema"] = json.loads(data.pop("schema_json"))
    data["summary_fields"] = json.loads(data["summary_fields"])
    data["key_fields"] = json.loads(data["key_fields"])
    data["archived"] = bool(data["archived"])
    return data


def _record_row(row: aiosqlite.Row) -> dict[str, Any]:
    data = dict(row)
    data["data"] = json.loads(data.pop("data_json"))
    data["archived"] = bool(data["archived"])
    return data


def _where(
    type_id: str,
    filters: Sequence[tuple[str, str, Any]],
    include_archived: bool,
    search: tuple[str, Sequence[str]] | None = None,
) -> tuple[str, list[Any]]:
    clauses = ["type_id = ?"]
    params: list[Any] = [type_id]
    if not include_archived:
        clauses.append("archived = 0")
    for field, op, value in filters:
        column = "json_extract(data_json, ?)"
        if op == "contains":
            clauses.append(f"instr(lower({column}), lower(?)) > 0")
        else:
            clauses.append(f"{column} {_COMPARE[op]} ?")
        params.extend([_path(field), int(value) if isinstance(value, bool) else value])
    if search is not None and search[1]:
        text, names = search
        marks = ",".join("?" * len(names))
        # Each word on its own, as item search matches them: any order, any of the text fields.
        for word in text.split():
            clauses.append(
                "EXISTS (SELECT 1 FROM json_each(data_json) WHERE type = 'text' "
                f"AND key IN ({marks}) AND instr(lower(value), lower(?)) > 0)"
            )
            params.extend([*names, word])
    return " AND ".join(clauses), params


class RecordsMixin(CacheHost):
    """SQL for record types, records, references and record-to-item links."""

    async def _one(self, sql: str, params: Sequence[Any]) -> aiosqlite.Row | None:
        async with self._require_conn().execute(sql, params) as cur:
            return await cur.fetchone()

    @writes
    async def create_record_type(
        self,
        *,
        project_id: str,
        name: str,
        purpose: str,
        schema_json: str,
        summary_fields: list[str],
        key_fields: list[str],
        mode: str,
        author: str,
    ) -> dict[str, Any]:
        """Store a new type at version 1 and its first history row."""
        conn = self._require_conn()
        type_id, now = new_ulid(), _now()
        try:
            await conn.execute(
                "INSERT INTO record_types (id, project_id, name, purpose, schema_json, "
                "summary_fields, key_fields, mode, version, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
                (
                    type_id,
                    project_id,
                    name,
                    purpose,
                    schema_json,
                    json.dumps(summary_fields),
                    json.dumps(key_fields),
                    mode,
                    author,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError(f"a record type named {name!r} already exists here") from e
        await self._write_type_version(type_id, 1, schema_json, "Created", author, now)
        created = await self.get_record_type(type_id)
        if created is None:
            raise AdapterError(
                backend="sqlite", message="record vanished right after it was written"
            )
        return created

    async def get_record_type(self, type_id: str) -> dict[str, Any] | None:
        row = await self._one("SELECT * FROM record_types WHERE id = ?", (type_id,))
        return None if row is None else _type_row(row)

    async def list_record_type_projects(self) -> list[str]:
        """Ids of the projects that have at least one active record type."""
        sql = "SELECT DISTINCT project_id FROM record_types WHERE archived = 0"
        async with self._require_conn().execute(sql) as cur:
            return [str(row["project_id"]) async for row in cur]

    async def find_record_type(self, project_id: str, name: str) -> dict[str, Any] | None:
        """The active type with this name in the project, matched case-insensitively."""
        row = await self._one(
            "SELECT * FROM record_types WHERE project_id = ? AND lower(name) = lower(?) "
            "AND archived = 0",
            (project_id, name),
        )
        return None if row is None else _type_row(row)

    async def list_record_types(
        self, project_id: str, *, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM record_types WHERE project_id = ?"
        if not include_archived:
            sql += " AND archived = 0"
        async with self._require_conn().execute(
            sql + " ORDER BY created_at, id", (project_id,)
        ) as cur:
            return [_type_row(row) async for row in cur]

    @writes
    async def update_record_type(
        self,
        type_id: str,
        *,
        schema_json: str,
        summary_fields: list[str],
        key_fields: list[str],
        mode: str,
        summary: str,
        author: str,
    ) -> dict[str, Any]:
        """Replace a type's definition, bump its version and write the history row."""
        conn = self._require_conn()
        now = _now()
        await conn.execute(
            "UPDATE record_types SET schema_json = ?, summary_fields = ?, key_fields = ?, "
            "mode = ?, version = version + 1, updated_at = ? WHERE id = ?",
            (schema_json, json.dumps(summary_fields), json.dumps(key_fields), mode, now, type_id),
        )
        updated = await self.get_record_type(type_id)
        if updated is None:
            raise AdapterError(
                backend="sqlite", message="record vanished right after it was written"
            )
        await self._write_type_version(
            type_id, int(updated["version"]), schema_json, summary, author, now
        )
        return updated

    @writes
    async def set_record_type_archived(self, type_id: str, archived: bool) -> None:
        await self._require_conn().execute(
            "UPDATE record_types SET archived = ?, updated_at = ? WHERE id = ?",
            (int(archived), _now(), type_id),
        )

    @writes
    async def insert_record(
        self,
        *,
        type_id: str,
        project_id: str,
        data_json: str,
        key_norm: str | None,
        author: str,
        validated_version: int,
    ) -> dict[str, Any]:
        record_id, now = new_ulid(), _now()
        try:
            await self._require_conn().execute(
                "INSERT INTO records (id, type_id, project_id, data_json, key_norm, "
                "validated_version, created_by, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    record_id,
                    type_id,
                    project_id,
                    data_json,
                    key_norm,
                    validated_version,
                    author,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError("a record with this key already exists") from e
        created = await self.get_record(record_id)
        if created is None:
            raise AdapterError(
                backend="sqlite", message="record vanished right after it was written"
            )
        return created

    @writes
    async def update_record(
        self, record_id: str, *, data_json: str, key_norm: str | None, validated_version: int
    ) -> dict[str, Any]:
        try:
            await self._require_conn().execute(
                "UPDATE records SET data_json = ?, key_norm = ?, validated_version = ?, "
                "updated_at = ? WHERE id = ?",
                (data_json, key_norm, validated_version, _now(), record_id),
            )
        except sqlite3.IntegrityError as e:
            raise ConflictError("a record with this key already exists") from e
        updated = await self.get_record(record_id)
        if updated is None:
            raise AdapterError(
                backend="sqlite", message="record vanished right after it was written"
            )
        return updated

    async def get_record(self, record_id: str) -> dict[str, Any] | None:
        row = await self._one("SELECT * FROM records WHERE id = ?", (record_id,))
        return None if row is None else _record_row(row)

    async def get_records_by_ids(self, record_ids: Sequence[str]) -> list[dict[str, Any]]:
        """Records for ``record_ids`` (any order); unknown ids are skipped."""
        found: list[dict[str, Any]] = []
        for chunk in chunks(list(record_ids)):
            sql = f"SELECT * FROM records WHERE id IN ({','.join('?' * len(chunk))})"
            async with self._require_conn().execute(sql, chunk) as cur:
                found.extend([_record_row(row) async for row in cur])
        return found

    async def find_record_by_key(self, type_id: str, key_norm: str) -> dict[str, Any] | None:
        """The record holding this key, archived or not."""
        row = await self._one(
            "SELECT * FROM records WHERE type_id = ? AND key_norm = ?", (type_id, key_norm)
        )
        return None if row is None else _record_row(row)

    async def list_records(
        self,
        type_id: str,
        *,
        filters: Sequence[tuple[str, str, Any]],
        sort: tuple[str, bool] | None,
        limit: int,
        offset: int = 0,
        include_archived: bool,
        search: tuple[str, Sequence[str]] | None = None,
        after: tuple[Any, str] | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Rows and the total match count; filter and sort field names are validated by callers.

        ``search`` is ``(words, text field names)``: a record matches when every word is in one
        of those fields, ignoring case and order. ``after`` is a keyset ``(sort value, id)``: the
        rows after it in this order, so a row archived or re-sorted meanwhile shifts nothing.
        Each row carries its ``sort_value`` (the sort field's value, else ``created_at``).
        """
        conn = self._require_conn()
        where, params = _where(type_id, filters, include_archived, search)
        async with conn.execute(f"SELECT COUNT(*) AS n FROM records WHERE {where}", params) as cur:
            total = int((await cur.fetchone())["n"])  # type: ignore[index]
        if sort is None:
            value, value_params = "created_at", []
            order, key, direction = "created_at, id", "(created_at, id)", ">"
            after_params = [] if after is None else [after[0], after[1]]
        else:
            # Missing values first going up, last going down, as SQLite sorts NULL; the flag keeps
            # a keyset comparison working across them (a NULL compares as unknown).
            value, value_params = "json_extract(data_json, ?)", [_path(sort[0])]
            way = "DESC" if sort[1] else "ASC"
            order = f"({value} IS NOT NULL) {way}, COALESCE({value}, 0) {way}, id {way}"
            key = f"(({value} IS NOT NULL), COALESCE({value}, 0), id)"
            direction = "<" if sort[1] else ">"
            after_params = (
                []
                if after is None
                else [int(after[0] is not None), 0 if after[0] is None else after[0], after[1]]
            )
        keyset, keyset_params = "", []
        if after is not None:
            keyset = f" AND {key} {direction} (?, ?, ?)" if sort else f" AND {key} > (?, ?)"
            keyset_params = [*(value_params * 2 if sort else []), *after_params]
        order_params = value_params * 2 if sort else []
        sql = (
            f"SELECT *, {value} AS sort_value FROM records WHERE {where}{keyset} "
            f"ORDER BY {order} LIMIT ? OFFSET ?"
        )
        bound = [*value_params, *params, *keyset_params, *order_params, limit, offset]
        async with conn.execute(sql, bound) as cur:
            return [_record_row(row) async for row in cur], total

    @writes
    async def rekey_records(self, type_id: str, keys: Mapping[str, str | None]) -> None:
        """Replace every record key of a type at once (cleared first, so keys can swap)."""
        conn = self._require_conn()
        await conn.execute("UPDATE records SET key_norm = NULL WHERE type_id = ?", (type_id,))
        await conn.executemany(
            "UPDATE records SET key_norm = ? WHERE id = ?",
            [(key, record_id) for record_id, key in keys.items() if key is not None],
        )

    @writes
    async def set_record_archived(self, record_id: str, archived: bool) -> None:
        await self._require_conn().execute(
            "UPDATE records SET archived = ?, updated_at = ? WHERE id = ?",
            (int(archived), _now(), record_id),
        )

    @writes
    async def delete_record(self, record_id: str) -> None:
        await self._require_conn().execute("DELETE FROM records WHERE id = ?", (record_id,))

    async def count_records(self, project_id: str) -> dict[str, int]:
        """Active records per type id in the project."""
        sql = (
            "SELECT type_id, COUNT(*) AS n FROM records "
            "WHERE project_id = ? AND archived = 0 GROUP BY type_id"
        )
        async with self._require_conn().execute(sql, (project_id,)) as cur:
            return {str(row["type_id"]): int(row["n"]) async for row in cur}

    @writes
    async def replace_record_refs(self, record_id: str, refs: Sequence[tuple[str, str]]) -> None:
        conn = self._require_conn()
        await conn.execute("DELETE FROM record_refs WHERE record_id = ?", (record_id,))
        await conn.executemany(
            "INSERT OR IGNORE INTO record_refs (record_id, field, target_id) VALUES (?, ?, ?)",
            [(record_id, field, target) for field, target in refs],
        )

    @writes
    async def _write_type_version(
        self, type_id: str, version: int, schema_json: str, summary: str, author: str, now: str
    ) -> None:
        await self._require_conn().execute(
            "INSERT INTO record_type_versions VALUES (?, ?, ?, ?, ?, ?)",
            (type_id, version, schema_json, summary, author, now),
        )

    async def list_referrers(
        self,
        record_id: str,
        *,
        limit: int,
        include_archived: bool = True,
        type_id: str | None = None,
        field: str | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Records pointing at this record, as ``{record_id, field, type_id}``, and the total."""
        conn = self._require_conn()
        where, params = "r.target_id = ?", [record_id]
        if not include_archived:
            where += " AND x.archived = 0"
        if type_id is not None:
            where += " AND x.type_id = ?"
            params.append(type_id)
        if field is not None:
            where += " AND r.field = ?"
            params.append(field)
        join = "FROM record_refs r JOIN records x ON x.id = r.record_id"
        async with conn.execute(f"SELECT COUNT(*) AS n {join} WHERE {where}", params) as cur:
            total = int((await cur.fetchone())["n"])  # type: ignore[index]
        sql = (
            "SELECT r.record_id AS record_id, r.field AS field, x.type_id AS type_id "
            f"{join} WHERE {where} ORDER BY x.created_at, x.id LIMIT ?"
        )
        async with conn.execute(sql, [*params, limit]) as cur:
            return [dict(row) async for row in cur], total

    async def count_referrers_by_field(self, record_id: str) -> list[dict[str, Any]]:
        sql = (
            "SELECT x.type_id AS type_id, r.field AS field, COUNT(*) AS count "
            "FROM record_refs r JOIN records x ON x.id = r.record_id "
            "WHERE r.target_id = ? AND x.archived = 0 GROUP BY x.type_id, r.field "
            "ORDER BY x.type_id, r.field"
        )
        async with self._require_conn().execute(sql, (record_id,)) as cur:
            return [dict(row) async for row in cur]

    @writes
    async def link_record_item(self, record_id: str, item_id: str, link_type: str) -> None:
        await self._require_conn().execute(
            "INSERT OR IGNORE INTO record_item_links (record_id, item_id, link_type, created_at) "
            "VALUES (?, ?, ?, ?)",
            (record_id, item_id, link_type, _now()),
        )

    @writes
    async def unlink_record_item(self, record_id: str, item_id: str, link_type: str) -> None:
        await self._require_conn().execute(
            "DELETE FROM record_item_links WHERE record_id = ? AND item_id = ? AND link_type = ?",
            (record_id, item_id, link_type),
        )

    async def list_record_item_links(self, record_id: str) -> list[dict[str, Any]]:
        sql = (
            "SELECT item_id, link_type, created_at FROM record_item_links "
            "WHERE record_id = ? ORDER BY created_at, item_id"
        )
        async with self._require_conn().execute(sql, (record_id,)) as cur:
            return [dict(row) async for row in cur]

    async def list_all_record_types(self) -> list[dict[str, Any]]:
        """Every record type in every project, archived too, oldest first (for the export)."""
        sql = "SELECT * FROM record_types ORDER BY created_at, id"
        async with self._require_conn().execute(sql) as cur:
            return [_type_row(row) async for row in cur]

    async def list_all_records(
        self, *, limit: int, after: tuple[str, str] | None = None
    ) -> list[dict[str, Any]]:
        """Records of every type, archived too, oldest first, keyset-paged after (created, id)."""
        sql, params = "SELECT * FROM records", []
        if after is not None:
            sql += " WHERE (created_at, id) > (?, ?)"
            params = list(after)
        sql += " ORDER BY created_at, id LIMIT ?"
        async with self._require_conn().execute(sql, [*params, limit]) as cur:
            return [_record_row(row) async for row in cur]

    async def list_all_record_item_links(self) -> list[dict[str, Any]]:
        """Every record-to-item link, oldest first (for the export)."""
        sql = (
            "SELECT record_id, item_id, link_type, created_at FROM record_item_links "
            "ORDER BY created_at, record_id, item_id, link_type"
        )
        async with self._require_conn().execute(sql) as cur:
            return [dict(row) async for row in cur]
