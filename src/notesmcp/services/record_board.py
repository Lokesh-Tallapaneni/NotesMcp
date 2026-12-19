"""A record type as a board: the first page of every column of one enum field, in one read."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.records import FieldKind
from notesmcp.services.record_reads import RecordFilter, find_records
from notesmcp.services.record_types import require_type

# Columns past this many options are refused: a board is for a short list of states.
MAX_COLUMNS = 40


class BoardColumn(TypedDict):
    # An option, "" for "No value", None for "Other values" (a value outside the options).
    key: str | None
    total: int
    next_cursor: str | None
    items: list[dict[str, Any]]


class RecordBoard(TypedDict):
    field: str
    columns: list[BoardColumn]


def column_filter(field: str, key: str | None, options: Sequence[str]) -> list[RecordFilter]:
    """The filters that pick one column's records; the client pages a column with the same."""
    if key is None:
        # ne also matches an empty field: those rows are taken out below and counted in "".
        return [RecordFilter(field, "ne", option) for option in options]
    if key == "":
        return [RecordFilter(field, "is_empty", None)]
    return [RecordFilter(field, "eq", key)]


async def record_board(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    *,
    field: str,
    filters: Sequence[RecordFilter] = (),
    q: str | None = None,
    order_by: str | None = None,
    order: str = "asc",
    fields: Sequence[str] | None = None,
    include_archived: bool = False,
    per_column: int = 25,
) -> RecordBoard:
    """Every column's first page and total, read together; each ``next_cursor`` continues
    through ``find_records`` with the table's filters plus ``column_filter``."""
    handle = await require_type(agg, project_id, type_name)
    grouped = handle.definition.field(field)
    if grouped is None or grouped.kind is not FieldKind.ENUM:
        raise RecordValidationError.single("field", "invalid_field", "an enum field", field)
    options = list(grouped.options)
    if len(options) > MAX_COLUMNS:
        raise RecordValidationError.single(
            "field", "too_many_options", f"at most {MAX_COLUMNS} options", len(options)
        )
    keys: list[str | None] = [*options, "", None]

    async def column(key: str | None) -> dict[str, Any]:
        return await find_records(
            agg,
            project_id,
            type_name,
            filters=[*filters, *column_filter(field, key, options)],
            order_by=order_by,
            order=order,
            fields=fields,
            limit=per_column,
            include_archived=include_archived,
            q=q,
            fit=True,
        )

    pages = await asyncio.gather(*(column(key) for key in keys))
    columns = [
        BoardColumn(
            key=key,
            total=int(page["total"]),
            next_cursor=page["next_cursor"],
            items=list(page["items"]),
        )
        for key, page in zip(keys, pages, strict=True)
    ]
    other, empty = columns[-1], columns[-2]
    other["total"] -= empty["total"]
    other["items"] = [row for row in other["items"] if row.get(field) not in (None, "")]
    return RecordBoard(field=field, columns=columns)


__all__ = ["MAX_COLUMNS", "BoardColumn", "RecordBoard", "column_filter", "record_board"]
