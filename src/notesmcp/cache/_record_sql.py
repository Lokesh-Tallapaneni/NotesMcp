"""SQL fragments for reading records: field paths, filters, and the order a list pages in."""

from __future__ import annotations

from collections.abc import Sequence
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
    if isinstance(field, tuple):
        name, key = field
        return "CAST(json_extract(data_json, ?) AS REAL)", [f'{_path(name)}."{key}"']
    return "json_extract(data_json, ?)", [_path(field)]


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
            clauses.append(f"({column} IS NULL OR {column} != ?)")
            column_params = [*column_params, *column_params]
        else:
            clauses.append(f"{column} {_COMPARE[op]} ?")
        params.extend([*column_params, int(value) if isinstance(value, bool) else value])
    if search is not None and search[1]:
        text, names = search
        marks = ",".join("?" * len(names))
        # Each word in any order, field or case; OR and NOT read as in item search.
        word = (
            "EXISTS (SELECT 1 FROM json_each(data_json) WHERE type = 'text' "
            f"AND key IN ({marks}) AND instr(ulower(value), ulower(?)) > 0)"
        )
        for left_out, alternatives in parse_search(text, lambda chunk: [chunk]):
            either = " OR ".join(" AND ".join([word] * len(words)) for words in alternatives)
            clauses.append(f"NOT ({either})" if left_out else f"({either})")
            params.extend(p for words in alternatives for w in words for p in (*names, w))
    return " AND ".join(clauses), params


def record_order(
    sort: tuple[FieldRef, bool] | None, after: tuple[Any, str] | None
) -> tuple[str, str, str, list[Any], list[Any]]:
    """The sort value expression, ORDER BY, keyset clause (rows after ``after``) and their
    parameters: ``(value, order, keyset, value_params, keyset_params)``.

    Without ``sort`` a list runs in creation order. With it, missing values come first going up
    and last going down, as SQLite sorts NULL; a flag keeps the keyset comparison working across
    them, since a NULL compares as unknown. The id breaks ties in the same direction.
    """
    if sort is None:
        keyset = "" if after is None else " AND (created_at, id) > (?, ?)"
        return "created_at", "created_at, id", keyset, [], [] if after is None else list(after)
    value, value_params = _column(sort[0])
    way, beyond = ("DESC", "<") if sort[1] else ("ASC", ">")
    order = f"({value} IS NOT NULL) {way}, COALESCE({value}, 0) {way}, id {way}"
    if after is None:
        return value, order, "", value_params, []
    last, last_id = after
    keyset = f" AND (({value} IS NOT NULL), COALESCE({value}, 0), id) {beyond} (?, ?, ?)"
    position = [int(last is not None), 0 if last is None else last, last_id]
    return value, order, keyset, value_params, [*value_params * 2, *position]
