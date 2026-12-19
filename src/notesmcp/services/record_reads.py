"""Reading records in small pieces: compact rows, filters, related records, limits and a cap."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import (
    NotFoundError,
    PageTooLargeError,
    RecordValidationError,
    ValidationError,
)
from notesmcp.core.record_model import is_iso_day
from notesmcp.core.record_values import (
    DATETIME_EXAMPLE,
    FieldRef,
    check_datetime,
    has_offset,
    is_decimal_amount,
)
from notesmcp.core.records import (
    TEXT_KINDS,
    FieldDef,
    FieldKind,
    RecordTypeDef,
    is_sortable,
)
from notesmcp.services.pagination import (
    clip_limit,
    query_fingerprint,
    read_record_cursor,
    record_cursor,
)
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
        FieldKind.DATETIME,
        FieldKind.URL,
        FieldKind.EMAIL,
        FieldKind.MONEY,
        FieldKind.PERCENT,
    }
)
# Not a field: named in ``fields``, a compact row carries the version a write checks against.
VERSION_FIELD = "updated_at"
_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte", "contains", "is_empty"})
# What a filter value must be for the fields stored as text.
_TEXT_LIKE = {
    FieldKind.DATE: "a date",
    FieldKind.REFERENCE: "a record id",
    FieldKind.DATETIME: DATETIME_EXAMPLE,
}
Operator = Literal["eq", "ne", "lt", "lte", "gt", "gte", "contains", "is_empty"]


def is_reference(field: FieldDef | None) -> bool:
    """A reference field, or a list whose items are references."""
    if field is None:
        return False
    if field.kind is FieldKind.REFERENCE:
        return True
    return field.kind is FieldKind.LIST and field.item is not None and is_reference(field.item)


@dataclass(slots=True, frozen=True)
class RecordFilter:
    """One condition on a scalar field; several filters on a read all have to hold."""

    field: str
    op: Operator
    value: Any


@dataclass(slots=True)
class RecordReader:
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
            if not is_reference(definition.field(name)):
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
        for name in definition.shown_fields() if definition else ():
            value = record["data"].get(name)
            if isinstance(value, str) and value:
                return value if len(value) <= CLIP_CHARS else value[:CLIP_CHARS]
        return str(record["id"])

    async def title_of(self, record_id: str) -> str:
        record = await self.record(record_id)
        return record_id if record is None else await self.title(record)

    async def reference_label(self, record_id: str) -> str:
        """A referenced record's title, marked when archived so it does not read as live."""
        record = await self.record(record_id)
        if record is None:
            return record_id
        title = await self.title(record)
        return f"{title} (archived)" if record["archived"] else title

    async def reference(self, field: FieldDef, value: Any) -> Any:
        if isinstance(value, list):
            shown = [i for i in value[:PREVIEW_ITEMS] if isinstance(i, str)]
            return {"count": len(value), "preview": [await self.reference_label(i) for i in shown]}
        return await self.reference_label(value) if isinstance(value, str) else value

    async def compact(
        self, definition: RecordTypeDef, record: Mapping[str, Any], names: Sequence[str]
    ) -> dict[str, Any]:
        row: dict[str, Any] = {"id": record["id"]}
        clipped: list[str] = []
        for name in names:
            field, value = definition.field(name), record["data"].get(name)
            if field is None and name == VERSION_FIELD:
                # For a client that writes the row back without overwriting a newer change.
                row[name] = record["updated_at"]
                continue
            if field is None or value is None:
                continue
            if is_reference(field):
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
            if name == "violations":
                continue
            value = record["data"].get(name)
            ids = value if isinstance(value, list) else [value]
            rows = []
            for target_id in [i for i in ids if isinstance(i, str)][:RELATED_SHOWN]:
                target = await self.record(target_id)
                target_def = await self.definition(target["type_id"]) if target else None
                if target is not None and target_def is not None:
                    row = await self.compact(target_def, target, target_def.shown_fields())
                    if target["archived"]:
                        row["archived"] = True
                    rows.append(row)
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
    reader = RecordReader(
        agg, {handle.row["id"]: handle.definition}, {handle.row["id"]: handle.row["name"]}
    )
    return await reader.compact(handle.definition, record, handle.definition.shown_fields())


async def record_titles(agg: AggregatorService, record_ids: Sequence[str]) -> dict[str, str]:
    """Each record's title (its first summary field with text, else its id), read in one query."""
    reader = RecordReader(agg, {}, {})
    await reader.prefetch(record_ids)
    return {i: await reader.title_of(i) for i in record_ids}


def record_view(record: Mapping[str, Any]) -> dict[str, Any]:
    """A stored record as callers see it: its id and data fields plus when it changed."""
    return {
        "id": record["id"],
        **record["data"],
        "archived": record["archived"],
        "created_at": record["created_at"],
        "updated_at": record["updated_at"],
    }


def _page_start(cursor: str | None, query: str, limit: int) -> tuple[tuple[Any, str] | None, int]:
    """The keyset a page starts after and its size, refused in the record error shape."""
    if limit < 1:
        raise RecordValidationError.single("limit", "invalid_limit", "at least 1", limit)
    try:
        position = read_record_cursor(cursor, query)
        after = None if position is None else (json.loads(position[0]), position[1])
    except (ValidationError, ValueError) as exc:
        raise RecordValidationError.single(
            "cursor", "invalid_cursor", "the next cursor of an earlier read of the same query"
        ) from exc
    return after, clip_limit(limit, limits.RECORD_MAX_LIMIT)


def _names(definition: RecordTypeDef) -> list[str]:
    return [f.name for f in definition.fields]


def _unknown_field(definition: RecordTypeDef, path: str, name: str) -> RecordValidationError:
    names = _names(definition)
    return RecordValidationError.single(
        path, "unknown_field", f"one of: {', '.join(names)}", name, names
    )


def _compared(field: FieldDef, where: str) -> FieldRef:
    """What a filter or sort on ``field`` compares; money only when one currency is fixed."""
    if field.kind is not FieldKind.MONEY:
        return field.name
    if field.currency is None:
        raise RecordValidationError.single(
            where, "filter_needs_currency", "a money field with a fixed currency", field.name
        )
    return (field.name, "amount")


def _check_filters(
    definition: RecordTypeDef, filters: Sequence[RecordFilter]
) -> list[tuple[FieldRef, str, Any]]:
    checked: list[tuple[FieldRef, str, Any]] = []
    for index, condition in enumerate(filters):
        field = definition.field(condition.field)
        where = f"filters[{index}]"
        if field is None or field.kind not in _FILTERABLE:
            raise _unknown_field(definition, f"{where}.field", condition.field)
        if condition.op not in _OPERATORS or (
            condition.op == "contains" and field.kind not in TEXT_KINDS
        ):
            raise RecordValidationError.single(
                f"{where}.op",
                "invalid_operator",
                "eq, ne, lt, lte, gt, gte, is_empty, "
                "or contains on text, a web address or an email",
                condition.op,
            )
        if condition.op == "is_empty":
            # A record without the field, or with null, has no value; the board's "No value" column.
            checked.append((_compared(field, f"{where}.field"), "is_empty", None))
            continue
        if not isinstance(condition.value, str | int | float | bool):
            raise RecordValidationError.single(
                f"{where}.value",
                "invalid_value",
                "one text, number or true/false value",
                _short(condition.value),
            )
        expected = _wrong_kind(field, condition.value)
        if expected is not None:
            # A value the field can never hold would quietly match nothing.
            raise RecordValidationError.single(
                f"{where}.value", "invalid_value", expected, condition.value, list(field.options)
            )
        value = condition.value
        if field.kind is FieldKind.DATETIME and isinstance(value, str):
            value = check_datetime(value)  # stored in UTC, so compared in UTC
        if field.kind is FieldKind.MONEY and isinstance(value, str):
            value = float(value)
        checked.append((_compared(field, f"{where}.field"), condition.op, value))
    return checked


def _wrong_kind(field: FieldDef, value: str | int | float | bool) -> str | None:
    """What the field's values look like, when ``value`` cannot be one of them."""
    if field.kind in (FieldKind.NUMBER, FieldKind.PERCENT):
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        return None if is_number else "a number"
    if field.kind is FieldKind.MONEY:
        is_amount = isinstance(value, int | float) and not isinstance(value, bool)
        is_amount = is_amount or (isinstance(value, str) and is_decimal_amount(value))
        return None if is_amount else "an amount such as 12.50"
    if field.kind is FieldKind.BOOLEAN:
        return None if isinstance(value, bool) else "true or false"
    if not isinstance(value, str):
        return _TEXT_LIKE.get(field.kind, "text")
    if field.kind is FieldKind.DATE and not is_iso_day(value):
        return "a date"
    if field.kind is FieldKind.DATETIME and not has_offset(value):
        return DATETIME_EXAMPLE
    if field.kind is FieldKind.ENUM and value not in field.options:
        return f"one of: {', '.join(field.options)}"
    return None


def _sort_ref(definition: RecordTypeDef, order_by: str) -> FieldRef:
    """What ``order_by`` sorts on: a record column, or a field whose kind has an order."""
    field = definition.field(order_by)
    if field is None:
        return order_by
    if field.kind is FieldKind.MONEY:
        return _compared(field, "order_by")
    if not is_sortable(field):
        sortable = [f.name for f in definition.fields if is_sortable(f)]
        expected = (
            "a field of the type it points at, by reading that type instead"
            if is_reference(field)
            else ", ".join(sortable) or "a field that has an order"
        )
        raise RecordValidationError.single("order_by", "invalid_sort", expected, order_by, sortable)
    return field.name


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


# What ``include`` can ask for besides a reference field; violations come as one map per page.
_ROW_EXTRAS = frozenset({"referenced_by", "violations"})


def _broken_in(
    broken: Mapping[str, list[dict[str, Any]]], rows: Sequence[Mapping[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    return {str(r["id"]): broken[str(r["id"])] for r in rows if str(r["id"]) in broken}


async def _with_violations(
    agg: AggregatorService, response: dict[str, Any], include: Sequence[str]
) -> dict[str, Any]:
    if "violations" not in include:
        return response
    ids = [str(row["id"]) for row in response["items"]]
    return {**response, "violations": await agg.cache.get_violations_by_ids(ids)}


def _check_include(definition: RecordTypeDef, include: Sequence[str]) -> None:
    for name in include:
        if name not in _ROW_EXTRAS and not is_reference(definition.field(name)):
            raise RecordValidationError.single(
                "include",
                "invalid_include",
                "a reference field, 'referenced_by' or 'violations'",
                name,
            )


def _text(response: Mapping[str, Any]) -> str:
    """The response as the characters an agent receives, not as escaped ASCII."""
    return json.dumps(response, separators=(",", ":"), ensure_ascii=False)


async def _one(
    reader: RecordReader, handle: TypeHandle, record_id: str, include: Sequence[str]
) -> dict[str, Any]:
    record = await reader.agg.cache.get_record(record_id)
    if record is None or record["type_id"] != handle.row["id"]:
        raise NotFoundError(f"record not found: {record_id}")
    row = {**record_view(record), **await reader.related(handle.definition, record, include)}
    page = {"total": 1, "limit": 1, "next_cursor": None, "items": [row]}
    return await _with_violations(reader.agg, page, include)


def _rows_that_fit(page: Callable[[int], dict[str, Any]], count: int, cap: int) -> int:
    """The most leading rows whose page stays under ``cap``; at least one, so a lone row too big is
    still refused by the caller's check."""
    low, high = 1, count
    while low < high:
        middle = (low + high + 1) // 2
        if len(_text(page(middle))) <= cap:
            low = middle
        else:
            high = middle - 1
    return min(low, count)


async def matching_records(
    agg: AggregatorService,
    handle: TypeHandle,
    filters: Sequence[RecordFilter],
    q: str | None,
    *,
    include_archived: bool,
    limit: int,
) -> list[dict[str, Any]]:
    """The stored records of one type that match ``filters`` and ``q``, as ``find_records`` reads
    them, oldest first; at most ``limit``."""
    definition = handle.definition
    words = (q or "").strip()
    text_fields = [f.name for f in definition.fields if f.kind in TEXT_KINDS]
    rows, _ = await agg.cache.list_records(
        handle.row["id"],
        filters=_check_filters(definition, filters),
        sort=None,
        limit=limit,
        include_archived=include_archived,
        search=(words, text_fields) if words else None,
    )
    return rows


async def find_records(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    *,
    record_id: str | None = None,
    filters: Sequence[RecordFilter] = (),
    order_by: str | None = None,
    order: str = "asc",
    fields: Sequence[str] | None = None,
    include: Sequence[str] = (),
    limit: int = limits.RECORD_DEFAULT_LIMIT,
    cursor: str | None = None,
    include_archived: bool = False,
    q: str | None = None,
    fit: bool = False,
) -> dict[str, Any]:
    """Read records of one type as small rows; ``record_id`` returns one full record instead.

    ``q`` keeps the records whose text fields contain those words (any case). A page over the
    response size cap is refused, unless ``fit`` asks for the leading rows that fit instead (with
    ``next_cursor`` at the first row left out); a single row over the cap is refused either way.
    """
    cap = agg.settings.records_max_response_chars
    handle = await require_type(agg, project_id, type_name)
    definition = handle.definition
    _check_include(definition, include)
    reader = RecordReader(
        agg, {handle.row["id"]: definition}, {handle.row["id"]: handle.row["name"]}
    )
    if record_id is not None:
        response = await _one(reader, handle, record_id, include)
    else:
        _check_names(definition, [order_by] if order_by else [], "order_by")
        if order not in ("asc", "desc"):
            raise RecordValidationError.single("order", "invalid_order", "asc or desc", order)
        descending = order == "desc"
        _check_names(definition, [n for n in fields or [] if n != VERSION_FIELD], "fields")
        conditions = _check_filters(definition, filters)
        words = (q or "").strip()
        text_fields = [f.name for f in definition.fields if f.kind in TEXT_KINDS]
        query = query_fingerprint(
            "find_records",
            handle.row["id"],
            conditions,
            order_by,
            descending,
            include_archived,
            words,
        )

        after, size = _page_start(cursor, query, limit)
        # One row past the page only says whether there is more.
        fetched, total = await agg.cache.list_records(
            handle.row["id"],
            filters=conditions,
            sort=(_sort_ref(definition, order_by), descending) if order_by else None,
            limit=size + 1,
            include_archived=include_archived,
            search=(words, text_fields) if words else None,
            after=after,
        )
        stored, more = fetched[:size], len(fetched) > size
        names = list(fields) if fields else list(definition.shown_fields())
        await reader.prefetch_references(definition, stored, [*names, *include])
        rows = []
        for record in stored:
            row = await reader.compact(definition, record, names)
            rows.append({**row, **await reader.related(definition, record, include)})
        broken = (
            await agg.cache.get_violations_by_ids([str(r["id"]) for r in stored])
            if "violations" in include
            else None
        )

        def page(count: int) -> dict[str, Any]:
            # A keyset, not an offset: a record archived or re-sorted meanwhile shifts nothing.
            last = stored[count - 1] if count else None
            follows = count < len(stored) or more
            shown = {} if broken is None else {"violations": _broken_in(broken, rows[:count])}
            return {
                **shown,
                "total": total,
                "limit": size,
                "next_cursor": (
                    record_cursor(json.dumps(last["sort_value"]), str(last["id"]), query)
                    if last is not None and follows
                    else None
                ),
                "items": rows[:count],
            }

        response = page(len(rows))
        if fit:
            response = page(_rows_that_fit(page, len(rows), cap))

    # A record read by id is already bounded by the record size limit, so only pages are capped.
    if record_id is None and len(_text(response)) > cap:
        raise PageTooLargeError(total=int(response["total"]), cap=cap)
    return response
