"""SQL fragments for reading records: field paths, filters, and the order a list pages in."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from notesmcp.cache._search import parse_search
from notesmcp.core.errors import ValidationError
from notesmcp.core.record_values import FieldRef

_COMPARE = {"eq": "=", "ne": "!=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def _path(field: str) -> str:
    """The JSON path of a top-level field, bound as a parameter so the name is never SQL.

    SQLite's JSON paths cannot escape a quote inside a quoted key, so such a name is refused.
    """
    if '"' in field:
        raise ValidationError(field="field", reason=f"field name {field!r} cannot hold a quote")
    return '$."' + field + '"'


def _column(field: FieldRef) -> tuple[str, list[Any]]:
    """The field's stored value, as JSON gives it (for presence and text matching)."""
    if isinstance(field, tuple):
        name, key = field
        return "CAST(json_extract(data_json, ?) AS DOUBLE PRECISION)", [f'{_path(name)}."{key}"']
    return "json_extract(data_json, ?)", [_path(field)]


def _number(field: FieldRef) -> tuple[str, list[Any]]:
    """The field as a number (a flag is 1 or 0), NULL when it holds anything else.

    Both backends then compare and sort numbers as numbers, never as text."""
    if isinstance(field, tuple):
        return _column(field)
    path = _path(field)
    return (
        "CASE WHEN json_type(data_json, ?) IN ('integer', 'real', 'true', 'false') "
        "THEN CAST(json_extract(data_json, ?) AS DOUBLE PRECISION) END",
        [path, path],
    )


def _text(field: FieldRef) -> tuple[str, list[Any]]:
    """The field as text, NULL when it holds anything else."""
    if isinstance(field, tuple):
        return "CAST(NULL AS TEXT)", []
    path = _path(field)
    return "CASE WHEN json_type(data_json, ?) = 'text' THEN json_extract(data_json, ?) END", [
        path,
        path,
    ]


def _typed(field: FieldRef, value: Any) -> tuple[str, list[Any]]:
    """The field in the type of the value it is compared with."""
    return _number(field) if isinstance(value, int | float) else _text(field)


def where_sql(
    type_id: str,
    filters: Sequence[tuple[FieldRef, str, Any]],
    include_archived: bool,
    search: tuple[str, Sequence[str]] | None = None,
) -> tuple[str, list[Any]]:
    """The WHERE clause of a record list: its type, archived, field filters and text search."""
    clauses = ["type_id = ?"]
    params: list[Any] = [type_id]
    if not include_archived:
        clauses.append("archived = 0")
    for field, op, value in filters:
        column, column_params = _column(field)
        if op == "is_empty":
            clauses.append(f"{column} IS NULL")
            params.extend(column_params)
            continue
        if op == "contains":
            clauses.append(f"instr(ulower({column}), ulower(?)) > 0")
        elif op == "ne":
            # A record without the value is "not" any value too.
            column, column_params = _typed(field, value)
            clauses.append(f"({column} IS NULL OR {column} != ?)")
            column_params = [*column_params, *column_params]
        else:
            column, column_params = _typed(field, value)
            clauses.append(f"{column} {_COMPARE[op]} ?")
        params.extend([*column_params, int(value) if isinstance(value, bool) else value])
    if search is not None and search[1]:
        text, names = search
        marks = ",".join("?" * len(names))
        # Each word in any order, field or case; OR and NOT read as in item search. All of a
        # record's text values (record_search_text) rule it out before its JSON is parsed.
        word = (
            "(instr(ulower((SELECT s.text FROM record_search_text s "
            "WHERE s.record_id = records.id)), ulower(?)) > 0 AND "
            "EXISTS (SELECT 1 FROM json_each(data_json) WHERE type = 'text' "
            f"AND key IN ({marks}) AND instr(ulower(value), ulower(?)) > 0))"
        )
        for left_out, alternatives in parse_search(text, lambda chunk: [chunk]):
            either = " OR ".join(" AND ".join([word] * len(words)) for words in alternatives)
            clauses.append(f"NOT ({either})" if left_out else f"({either})")
            params.extend(p for words in alternatives for w in words for p in (w, *names, w))
    return " AND ".join(clauses), params


@dataclass(frozen=True, slots=True)
class RecordOrder:
    """How a record list is ordered: its sort columns, keyset clause and ORDER BY, each with the
    parameters its ``?`` marks take, in that order."""

    select: str
    select_params: list[Any]
    keyset: str
    keyset_params: list[Any]
    order: str
    order_params: list[Any]


def record_order(sort: tuple[FieldRef, bool] | None, after: tuple[Any, str] | None) -> RecordOrder:
    """The order a record list pages in; ``after`` is the last row's ``(sort_value, id)``.

    Without ``sort`` a list runs in creation order. With it, missing values come first going up
    and last going down; numbers compare as numbers and text as text, under keys that are never
    NULL, so the keyset comparison and the order agree on both backends. The id breaks ties in
    the same direction. Each row selects ``sort_number`` and ``sort_text`` (see ``sort_value``).
    """
    if sort is None:
        keyset = "" if after is None else " AND (created_at, id) > (?, ?)"
        return RecordOrder(
            "CAST(NULL AS DOUBLE PRECISION) AS sort_number, created_at AS sort_text",
            [],
            keyset,
            [] if after is None else list(after),
            "created_at, id",
            [],
        )
    field, descending = sort
    stored, stored_params = _column(field)
    number, number_params = _number(field)
    text, text_params = _text(field)
    keys = [
        (f"CASE WHEN {stored} IS NULL THEN 0 ELSE 1 END", stored_params),
        (f"COALESCE({number}, 0)", number_params),
        (f"COALESCE({text}, '')", text_params),
        ("id", []),
    ]
    key_params = [p for _, params in keys for p in params]
    way, beyond = ("DESC", "<") if descending else ("ASC", ">")
    keyset, keyset_params = "", []
    if after is not None:
        last, last_id = after
        is_number = isinstance(last, int | float)
        keyset = f" AND ({', '.join(k for k, _ in keys)}) {beyond} (?, ?, ?, ?)"
        keyset_params = [
            *key_params,
            int(last is not None),
            last if is_number else 0,
            last if isinstance(last, str) else "",
            last_id,
        ]
    return RecordOrder(
        f"{number} AS sort_number, {text} AS sort_text",
        [*number_params, *text_params],
        keyset,
        keyset_params,
        ", ".join(f"{k} {way}" for k, _ in keys),
        key_params,
    )


def sort_value(row: dict[str, Any]) -> Any:
    """A row's sort key from its ``sort_number`` / ``sort_text`` (removed from the row)."""
    number, text = row.pop("sort_number"), row.pop("sort_text")
    if number is None:
        return text
    return int(number) if float(number).is_integer() else float(number)
