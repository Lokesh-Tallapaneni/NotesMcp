"""What a records table can sort and filter on, and the empty-value rule of ne."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
COMPANY = RecordTypeDef(
    name="Company", purpose="c", fields=(FieldDef("name", FieldKind.TEXT, required=True),)
)
LEAD = RecordTypeDef(
    name="Lead",
    purpose="leads",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("notes", FieldKind.TEXT, long=True),
        FieldDef("amount", FieldKind.NUMBER),
        FieldDef("won", FieldKind.BOOLEAN),
        FieldDef("stage", FieldKind.ENUM, options=("new", "won")),
        FieldDef("site", FieldKind.URL),
        FieldDef("price", FieldKind.MONEY, currency="EUR"),
        FieldDef("any_price", FieldKind.MONEY),
        FieldDef("company", FieldKind.REFERENCE, target_type="Company"),
        FieldDef("tags", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT)),
        FieldDef("address", FieldKind.OBJECT, fields=(FieldDef("city", FieldKind.TEXT),)),
    ),
)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService) -> str:
    project = str((await agg.create_project("Sales")).id)
    for type_def in (COMPANY, LEAD):
        await record_types.define_type(agg, project, type_def, author=AUTHOR)
    return project


async def _write(agg: AggregatorService, project: str, **values: Any) -> None:
    await records.write_record(agg, project, "Lead", values, author=AUTHOR)


async def _names(agg: AggregatorService, project: str, **kwargs: Any) -> list[str]:
    found = await record_reads.find_records(
        agg, project, "Lead", fields=["name"], limit=50, **kwargs
    )
    return [row["name"] for row in found["items"]]


async def test_the_definition_says_what_a_table_can_filter_and_sort(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    described = await record_types.describe_types(agg, project, "Lead")
    assert described["filterable"] == {
        "name": ["contains", "eq", "ne"],
        "notes": ["contains", "eq", "ne"],
        "amount": ["eq", "ne", "lt", "lte", "gt", "gte"],
        "won": ["eq", "ne"],
        "stage": ["eq", "ne"],
        "site": ["contains", "eq", "ne"],
        "price": ["eq", "ne", "lt", "lte", "gt", "gte"],
        "company": ["eq", "ne"],
    }
    assert described["sortable"] == ["name", "amount", "won", "stage", "site", "price"]


@pytest.mark.parametrize("field", ["notes", "tags", "address", "company"])
async def test_a_field_without_an_order_cannot_be_sorted(
    agg: AggregatorService, field: str
) -> None:
    project = await _project(agg)
    with pytest.raises(RecordValidationError) as caught:
        await _names(agg, project, order_by=field)
    error = caught.value.errors[0]
    assert (error["path"], error["rule"], error["received"]) == ("order_by", "invalid_sort", field)
    assert error["options"] == ["name", "amount", "won", "stage", "site", "price"]
    if field == "company":
        assert "type it points at" in error["expected"]


async def test_fields_with_an_order_still_sort(agg: AggregatorService) -> None:
    project = await _project(agg)
    for name, site, won in (
        ("b", "https://b.example.com/", True),
        ("a", "https://a.example.com/", False),
    ):
        await _write(agg, project, name=name, site=site, won=won)
    assert await _names(agg, project, order_by="site") == ["a", "b"]
    assert await _names(agg, project, order_by="won", order="desc") == ["b", "a"]


async def test_ne_also_matches_a_record_without_the_value(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _write(agg, project, name="won", stage="won")
    await _write(agg, project, name="new", stage="new")
    await _write(agg, project, name="blank")
    ne = [RecordFilter(field="stage", op="ne", value="won")]
    eq = [RecordFilter(field="stage", op="eq", value="won")]
    assert sorted(await _names(agg, project, filters=ne)) == ["blank", "new"]
    assert await _names(agg, project, filters=eq) == ["won"]


async def test_is_empty_matches_a_record_without_the_value_and_ignores_any_value(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    await _write(agg, project, name="won", stage="won")
    await _write(agg, project, name="blank")
    await _write(agg, project, name="cheap", price={"amount": "1.00", "currency": "EUR"})
    empty = [RecordFilter(field="stage", op="is_empty", value="anything")]
    assert sorted(await _names(agg, project, filters=empty)) == ["blank", "cheap"]
    no_price = [RecordFilter(field="price", op="is_empty", value=None)]
    assert sorted(await _names(agg, project, filters=no_price)) == ["blank", "won"]


async def test_a_row_carries_its_version_only_when_asked(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _write(agg, project, name="a", stage="new")
    plain = await record_reads.find_records(agg, project, "Lead", fields=["name"])
    versioned = await record_reads.find_records(
        agg, project, "Lead", fields=["name", "stage", "updated_at"]
    )
    full = await record_reads.find_records(agg, project, "Lead", record_id=plain["items"][0]["id"])
    assert "updated_at" not in plain["items"][0]
    assert versioned["items"][0]["updated_at"] == full["items"][0]["updated_at"]
    assert versioned["items"][0]["stage"] == "new"
