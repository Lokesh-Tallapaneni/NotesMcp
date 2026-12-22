"""A record board: the first page of every column of one enum field, in one read."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.records import RecordTypeDef
from notesmcp.services import record_types, records
from notesmcp.services.record_board import column_filter, record_board
from notesmcp.services.record_reads import RecordFilter, find_records
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
DEAL = {
    "name": "Deal",
    "mode": "report",
    "fields": [
        {"name": "name", "kind": "text", "required": True},
        {"name": "stage", "kind": "enum", "options": ["new", "won"]},
        {"name": "size", "kind": "number"},
    ],
}


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService, deals: list[dict[str, Any]]) -> str:
    project = str((await agg.create_project("Sales")).id)
    await record_types.define_type(agg, project, RecordTypeDef.from_json(DEAL), author=AUTHOR)
    for values in deals:
        await records.write_record(agg, project, "Deal", values, author=AUTHOR)
    return project


def _shape(board: Any) -> list[tuple[Any, int, list[str]]]:
    return [(c["key"], c["total"], [r["name"] for r in c["items"]]) for c in board["columns"]]


async def test_every_column_comes_with_its_total_and_other_holds_only_stray_values(
    agg: AggregatorService,
) -> None:
    project = await _project(
        agg,
        [
            {"name": "A", "stage": "new"},
            {"name": "B", "stage": "won"},
            {"name": "C"},
            {"name": "D", "stage": "lost"},  # report mode keeps a value outside the options
            {"name": "E", "stage": "new"},
        ],
    )
    board = await record_board(agg, project, "Deal", field="stage", fields=["name", "stage"])
    assert _shape(board) == [
        ("new", 2, ["A", "E"]),
        ("won", 1, ["B"]),
        ("", 1, ["C"]),
        (None, 1, ["D"]),
    ]


async def test_the_tables_filters_and_search_narrow_every_column(agg: AggregatorService) -> None:
    project = await _project(
        agg,
        [
            {"name": "Big new", "stage": "new", "size": 9},
            {"name": "Small new", "stage": "new", "size": 1},
            {"name": "Big won", "stage": "won", "size": 8},
        ],
    )
    board = await record_board(
        agg,
        project,
        "Deal",
        field="stage",
        filters=[RecordFilter("size", "gt", 5)],
        q="big",
        fields=["name"],
    )
    assert [(c["key"], c["total"]) for c in board["columns"]] == [
        ("new", 1),
        ("won", 1),
        ("", 0),
        (None, 0),
    ]


async def test_a_columns_cursor_continues_through_find_with_the_same_filters(
    agg: AggregatorService,
) -> None:
    project = await _project(agg, [{"name": f"N{n}", "stage": "new"} for n in range(3)])
    board = await record_board(agg, project, "Deal", field="stage", fields=["name"], per_column=2)
    first = board["columns"][0]
    assert first["total"] == 3 and first["next_cursor"] is not None
    rest = await find_records(
        agg,
        project,
        "Deal",
        filters=column_filter("stage", "new", ["new", "won"]),
        fields=["name"],
        limit=2,
        cursor=first["next_cursor"],
        fit=True,
    )
    assert [r["name"] for r in [*first["items"], *rest["items"]]] == ["N0", "N1", "N2"]


@pytest.mark.parametrize("field", ["size", "nope"])
async def test_a_field_that_is_not_an_enum_is_refused(agg: AggregatorService, field: str) -> None:
    project = await _project(agg, [])
    with pytest.raises(RecordValidationError) as refused:
        await record_board(agg, project, "Deal", field=field)
    assert refused.value.errors[0]["path"] == "field"
