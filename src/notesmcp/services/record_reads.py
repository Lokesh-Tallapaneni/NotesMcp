"""Reading records in small pieces: compact rows, filters, related records, limits and a cap."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError, RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services.record_types import TypeHandle, require_type

CLIP_CHARS = 200
PREVIEW_ITEMS = 3
RELATED_SHOWN = 10
_REFERRER_SCAN = 50
_FILTERABLE = frozenset(
    {
        FieldKind.TEXT,
        FieldKind.NUMBER,
        FieldKind.BOOLEAN,
        FieldKind.DATE,
        FieldKind.ENUM,
        FieldKind.REFERENCE,
    }
)
_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte", "contains"})
Operator = Literal["eq", "ne", "lt", "lte", "gt", "gte", "contains"]


def _is_reference(field: FieldDef | None) -> bool:
    """A reference field, or a list whose items are references."""
    if field is None:
        return False
    if field.kind is FieldKind.REFERENCE:
        return True
    return field.kind is FieldKind.LIST and field.item is not None and _is_reference(field.item)


@dataclass(slots=True, frozen=True)
class RecordFilter:
    """One condition on a scalar field; several filters on a read all have to hold."""

    field: str
    op: Operator
    value: Any


@dataclass(slots=True)
class _Reader:
    """Per-call lookups so a page of rows fetches each related type and record once."""

    agg: AggregatorService
    definitions: dict[str, RecordTypeDef]
    type_names: dict[str, str]
    records: dict[str, dict[str, Any] | None] = field(default_factory=dict)

    async def prefetch(self, record_ids: Sequence[str]) -> None:
        """Read the records not seen yet in one query, so titles of a page cost no extra reads."""
        missing = sorted({i for i in record_ids if i not in self.records})
        if not missing:
            return
        self.records.update(dict.fromkeys(missing))
        for record in await self.agg.cache.get_records_by_ids(missing):
            self.records[str(record["id"])] = record

    async def record(self, record_id: str) -> dict[str, Any] | None:
        await self.prefetch([record_id])
        return self.records[record_id]

    async def prefetch_references(
        self,
        definition: RecordTypeDef,
        stored: Sequence[Mapping[str, Any]],
        names: Sequence[str],
    ) -> None:
        """Every record that ``names`` of these records point at, read in one query."""
        ids: list[str] = []
        for name in names:
            if not _is_reference(definition.field(name)):
                continue
            for record in stored:
                value = record["data"].get(name)
                ids.extend(
                    i for i in (value if isinstance(value, list) else [value]) if isinstance(i, str)
                )
        await self.prefetch(ids)

    async def definition(self, type_id: str) -> RecordTypeDef | None:
        if type_id not in self.definitions:
            row = await self.agg.cache.get_record_type(type_id)
            if row is None:
                return None
            self.definitions[type_id] = RecordTypeDef.from_json(row["schema"])
            self.type_names[type_id] = row["name"]
        return self.definitions[type_id]

    async def title(self, record: Mapping[str, Any]) -> str:
        """The first summary field of the record that has text, else its id."""
        definition = await self.definition(record["type_id"])
        for name in definition.summary_fields if definition else ():
            value = record["data"].get(name)
            if isinstance(value, str) and value:
                return value if len(value) <= CLIP_CHARS else value[:CLIP_CHARS]
        return str(record["id"])

    async def title_of(self, record_id: str) -> str:
        record = await self.record(record_id)
        return record_id if record is None else await self.title(record)

    async def reference(self, field: FieldDef, value: Any) -> Any:
        if isinstance(value, list):
            titles = [await self.title_of(i) for i in value[:PREVIEW_ITEMS] if isinstance(i, str)]
            return {"count": len(value), "preview": titles}
        return await self.title_of(value) if isinstance(value, str) else value

    async def compact(
        self, definition: RecordTypeDef, record: Mapping[str, Any], names: Sequence[str]
    ) -> dict[str, Any]:
        row: dict[str, Any] = {"id": record["id"]}
        clipped: list[str] = []
        for name in names:
            field, value = definition.field(name), record["data"].get(name)
            if field is None or value is None:
                continue
            if _is_reference(field):
                row[name] = await self.reference(field, value)
            elif isinstance(value, str) and len(value) > CLIP_CHARS:
                row[name] = value[:CLIP_CHARS] + "…"
                clipped.append(name)
            else:
                row[name] = value
        if clipped:
            row["text_clipped"] = clipped
        return row

    async def related(
        self, definition: RecordTypeDef, record: Mapping[str, Any], include: Sequence[str]
    ) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        expanded: dict[str, list[dict[str, Any]]] = {}
        for name in include:
            if name == "referenced_by":
                extra["referenced_by"] = await self.referenced_by(record["id"])
                continue
            value = record["data"].get(name)
            ids = value if isinstance(value, list) else [value]
            rows = []
            for target_id in [i for i in ids if isinstance(i, str)][:RELATED_SHOWN]:
                target = await self.record(target_id)
                target_def = await self.definition(target["type_id"]) if target else None
                if target is not None and target_def is not None:
                    rows.append(await self.compact(target_def, target, target_def.summary_fields))
            expanded[name] = rows
        if expanded:
            extra["related"] = expanded
        return extra

    async def referenced_by(self, record_id: str) -> list[dict[str, Any]]:
        counts = await self.agg.cache.count_referrers_by_field(record_id)
        entries = []
        for group in counts:
            referrers, _ = await self.agg.cache.list_referrers(
                record_id,
                limit=PREVIEW_ITEMS,
                include_archived=False,
                type_id=group["type_id"],
                field=group["field"],
            )
            await self.prefetch([str(row["record_id"]) for row in referrers])
            titles = [await self.title_of(row["record_id"]) for row in referrers]
            await self.definition(group["type_id"])
            entries.append(
                {
                    "type": self.type_names.get(group["type_id"], group["type_id"]),
                    "field": group["field"],
                    "count": group["count"],
                    "preview": titles,
                }
            )
        return entries


async def compact_record(
    agg: AggregatorService, handle: TypeHandle, record: Mapping[str, Any]
) -> dict[str, Any]:
    """One record as the compact row a list shows: its id and the type's summary fields."""
    reader = _Reader(
        agg, {handle.row["id"]: handle.definition}, {handle.row["id"]: handle.row["name"]}
    )
    return await reader.compact(handle.definition, record, handle.definition.summary_fields)


def record_view(record: Mapping[str, Any]) -> dict[str, Any]:
    """A stored record as callers see it: its id and data fields plus when it changed."""
    return {
        "id": record["id"],
        **record["data"],
        "archived": record["archived"],
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
    }


def _fingerprint(*parts: Any) -> str:
    """A short digest of the query a cursor belongs to."""
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _decode_cursor(cursor: str | None, fingerprint: str) -> int:
    if cursor is None:
        return 0
    try:
        label, offset_text, query = base64.urlsafe_b64decode(cursor.encode()).decode().split(":")
        offset = int(offset_text)
    except (ValueError, UnicodeError) as exc:
        raise _bad_cursor() from exc
    if label != "o" or offset < 0 or query != fingerprint:
        raise _bad_cursor()
    return offset


def _bad_cursor() -> RecordValidationError:
    return RecordValidationError.single(
        "cursor", "invalid_cursor", "the next cursor of an earlier read of the same query"
    )


def _encode_cursor(offset: int, fingerprint: str) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}:{fingerprint}".encode()).decode()


def _names(definition: RecordTypeDef) -> list[str]:
    return [f.name for f in definition.fields]


def _unknown_field(definition: RecordTypeDef, path: str, name: str) -> RecordValidationError:
    names = _names(definition)
    return RecordValidationError.single(
        path, "unknown_field", f"one of: {', '.join(names)}", name, names
    )


def _check_filters(
    definition: RecordTypeDef, filters: Sequence[RecordFilter]
) -> list[tuple[str, str, Any]]:
    checked: list[tuple[str, str, Any]] = []
    for index, condition in enumerate(filters):
        field = definition.field(condition.field)
        where = f"filters[{index}]"
        if field is None or field.kind not in _FILTERABLE:
            raise _unknown_field(definition, f"{where}.field", condition.field)
        if condition.op not in _OPERATORS or (
            condition.op == "contains" and field.kind is not FieldKind.TEXT
        ):
            raise RecordValidationError.single(
                f"{where}.op",
                "invalid_operator",
                "eq, ne, lt, lte, gt, gte, or contains on text",
                condition.op,
            )
        if not isinstance(condition.value, str | int | float | bool):
            raise RecordValidationError.single(
                f"{where}.value",
                "invalid_value",
                "one text, number or true/false value",
                _short(condition.value),
            )
        checked.append((condition.field, condition.op, condition.value))
    return checked


def _short(value: Any) -> Any:
    return (
        value
        if value is None or isinstance(value, str | int | float | bool)
        else type(value).__name__
    )


def _check_names(definition: RecordTypeDef, names: Sequence[str], where: str) -> None:
    for name in names:
        if definition.field(name) is None:
            raise _unknown_field(definition, where, name)


def _check_include(definition: RecordTypeDef, include: Sequence[str]) -> None:
    for name in include:
        if name != "referenced_by" and not _is_reference(definition.field(name)):
            raise RecordValidationError.single(
                "include", "invalid_include", "a reference field, or 'referenced_by'", name
            )


def _text(response: Mapping[str, Any]) -> str:
    """The response as the characters an agent receives, not as escaped ASCII."""
    return json.dumps(response, separators=(",", ":"), ensure_ascii=False)


def _too_large(total: int, cap: int) -> dict[str, Any]:
    hint = "add a filter, lower the limit, or select fewer fields to read a smaller page"
    return {
        "total": total,
        "truncated": True,
        "next_cursor": None,
        "rows": [],
        "error": {
            "code": "too_large",
            "message": f"the response would be over {cap} characters",
            "hint": hint,
        },
    }


async def _one(
    reader: _Reader, handle: TypeHandle, record_id: str, include: Sequence[str]
) -> dict[str, Any]:
    record = await reader.agg.cache.get_record(record_id)
    if record is None or record["type_id"] != handle.row["id"]:
        raise NotFoundError(f"record not found: {record_id}")
    row = {**record_view(record), **await reader.related(handle.definition, record, include)}
    return {"total": 1, "truncated": False, "next_cursor": None, "rows": [row]}


async def find_records(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    *,
    record_id: str | None = None,
    filters: Sequence[RecordFilter] = (),
    sort: str | None = None,
    descending: bool = False,
    fields: Sequence[str] | None = None,
    include: Sequence[str] = (),
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    cursor: str | None = None,
    include_archived: bool = False,
    q: str | None = None,
) -> dict[str, Any]:
    """Read records of one type as small rows; ``record_id`` returns one full record instead.

    ``q`` keeps the records whose text fields contain those words (any case).
    """
    handle = await require_type(agg, project_id, type_name)
    definition = handle.definition
    _check_include(definition, include)
    reader = _Reader(agg, {handle.row["id"]: definition}, {handle.row["id"]: handle.row["name"]})
    if record_id is not None:
        response = await _one(reader, handle, record_id, include)
    else:
        if limit < 1:
            raise RecordValidationError.single("limit", "invalid_limit", "at least 1", limit)
        _check_names(definition, [sort] if sort else [], "sort")
        _check_names(definition, fields or [], "fields")
        conditions = _check_filters(definition, filters)
        words = (q or "").strip()
        text_fields = [f.name for f in definition.fields if f.kind is FieldKind.TEXT]
        query = _fingerprint(
            handle.row["id"], conditions, sort, descending, include_archived, words
        )

        offset = _decode_cursor(cursor, query)
        size = min(limit, limits.RECORD_MAX_LIMIT)
        stored, total = await agg.cache.list_records(
            handle.row["id"],
            filters=conditions,
            sort=(sort, descending) if sort else None,
            limit=size,
            offset=offset,
            include_archived=include_archived,
            search=(words, text_fields) if words else None,
        )
        names = list(fields) if fields else list(definition.summary_fields)
        await reader.prefetch_references(definition, stored, [*names, *include])
        rows = []
        for record in stored:
            row = await reader.compact(definition, record, names)
            rows.append({**row, **await reader.related(definition, record, include)})
        more = offset + len(stored) < total
        response = {
            "total": total,
            "truncated": more,
            "next_cursor": _encode_cursor(offset + len(stored), query) if more else None,
            "rows": rows,
        }
    cap = agg.settings.records_max_response_chars
    # A record read by id is already bounded by the record size limit, so only pages are capped.
    if record_id is None and len(_text(response)) > cap:
        return _too_large(int(response["total"]), cap)
    return response
