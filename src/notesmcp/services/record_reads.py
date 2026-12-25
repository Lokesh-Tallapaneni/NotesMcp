"""Reading records in small pieces: compact rows, filters, related records, limits and a cap."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import (
    NotFoundError,
    PageTooLargeError,
    RecordValidationError,
    ValidationError,
)
from notesmcp.core.record_model import is_iso_day, split_hidden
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
from notesmcp.services.record_reader import (
    VERSION_FIELD,
    RecordReader,
    is_reference,
)
from notesmcp.services.record_types import TypeHandle, require_type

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
_OPERATORS = frozenset({"eq", "ne", "lt", "lte", "gt", "gte", "contains", "is_empty"})
# What a filter value must be for the fields stored as text.
_TEXT_LIKE = {
    FieldKind.DATE: "a date",
    FieldKind.REFERENCE: "a record id",
    FieldKind.DATETIME: DATETIME_EXAMPLE,
}
Operator = Literal["eq", "ne", "lt", "lte", "gt", "gte", "contains", "is_empty"]


@dataclass(slots=True, frozen=True)
class RecordFilter:
    """One condition on a scalar field; several filters on a read all have to hold."""

    field: str
    op: Operator
    value: Any


async def compact_record(
    agg: AggregatorService, handle: TypeHandle, record: Mapping[str, Any]
) -> dict[str, Any]:
    """One record as the compact row a list shows: its id and the type's summary fields."""
    return (await compact_records(agg, handle, [record]))[0]


async def compact_records(
    agg: AggregatorService, handle: TypeHandle, records: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Compact rows of ``records``, in order, with every record their summary fields point at
    read in one query (a page of rows never reads its references one at a time)."""
    reader = RecordReader(
        agg, {handle.row["id"]: handle.definition}, {handle.row["id"]: handle.row["name"]}
    )
    names = handle.definition.shown_fields()
    await reader.prefetch_references(handle.definition, records, names)
    return [await reader.compact(handle.definition, record, names) for record in records]


def record_view(record: Mapping[str, Any], definition: RecordTypeDef) -> dict[str, Any]:
    """A stored record as callers see it: its id, its type's fields and when it changed."""
    return {
        "id": record["id"],
        **split_hidden(definition.fields, record["data"])[0],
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
    return {**response, "violations": await agg.cache.records.get_violations_by_ids(ids)}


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
    record = await reader.agg.cache.records.get_record(record_id)
    if record is None or record["type_id"] != handle.row["id"]:
        raise NotFoundError(f"record not found: {record_id}")
    row = {
        **record_view(record, handle.definition),
        **await reader.related(handle.definition, record, include),
    }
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
    rows, _ = await agg.cache.records.list_records(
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
    return await find_records_of(
        agg,
        await require_type(agg, project_id, type_name),
        record_id=record_id,
        filters=filters,
        order_by=order_by,
        order=order,
        fields=fields,
        include=include,
        limit=limit,
        cursor=cursor,
        include_archived=include_archived,
        q=q,
        fit=fit,
    )


async def find_records_of(
    agg: AggregatorService,
    handle: TypeHandle,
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
    """:func:`find_records` for a type already resolved (a board reads many columns of one)."""
    cap = agg.settings.records_max_response_chars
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
        fetched, total = await agg.cache.records.list_records(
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
        await reader.prefetch_references(definition, stored, names, expanded=include)
        rows = []
        for record in stored:
            row = await reader.compact(definition, record, names)
            rows.append({**row, **await reader.related(definition, record, include)})
        broken = (
            await agg.cache.records.get_violations_by_ids([str(r["id"]) for r in stored])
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
