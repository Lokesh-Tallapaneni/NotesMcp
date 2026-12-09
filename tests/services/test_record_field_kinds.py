"""Writing, filtering and sorting records with datetime, url, email, money and percent fields."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
DEAL = RecordTypeDef(
    name="Deal",
    purpose="deals",
    mode="enforce",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("closes", FieldKind.DATETIME),
        FieldDef("site", FieldKind.URL),
        FieldDef("contact", FieldKind.EMAIL),
        FieldDef("value", FieldKind.MONEY, currency="EUR"),
        FieldDef("any_value", FieldKind.MONEY),
        FieldDef("share", FieldKind.PERCENT, precision=1),
    ),
)


@pytest.fixture
async def agg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AggregatorService]:
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Europe/Berlin")
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService) -> str:
    project = str((await agg.create_project("Sales")).id)
    await record_types.define_type(agg, project, DEAL, author=AUTHOR)
    return project


async def _write(agg: AggregatorService, project: str, **values: Any) -> dict[str, Any]:
    result = await records.write_record(agg, project, "Deal", values, author=AUTHOR)
    return dict(result.record["data"])


async def _refused(agg: AggregatorService, project: str, **values: Any) -> list[dict[str, Any]]:
    with pytest.raises(RecordValidationError) as caught:
        await _write(agg, project, **values)
    return list(caught.value.details["errors"])


async def test_a_datetime_without_an_offset_is_read_in_the_server_zone(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    stored = await _write(agg, project, name="a", closes="2026-12-09 10:30")
    assert stored["closes"] == "2026-12-09T09:30:00Z"


async def test_a_datetime_in_words_is_resolved_before_it_is_checked(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    stored = await _write(agg, project, name="a", closes="tomorrow 3pm")
    assert stored["closes"].endswith(":00Z")


async def test_a_time_inside_a_clock_change_gap_is_refused_by_name(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    errors = await _refused(agg, project, name="a", closes="2026-03-29 02:30")
    assert [(e["path"], e["rule"]) for e in errors] == [("closes", "datetime")]
    assert errors[0]["expected"] == "a time that exists in Europe/Berlin"


async def test_an_ambiguous_time_takes_the_earlier_instant(agg: AggregatorService) -> None:
    project = await _project(agg)
    stored = await _write(agg, project, name="a", closes="2026-10-25 02:30")
    assert stored["closes"] == "2026-10-25T00:30:00Z"


async def test_words_that_are_not_a_time_say_so(agg: AggregatorService) -> None:
    project = await _project(agg)
    errors = await _refused(agg, project, name="a", closes="sometime soon")
    assert [(e["path"], e["rule"]) for e in errors] == [("closes", "datetime")]


async def _seed(agg: AggregatorService) -> str:
    project = await _project(agg)
    rows = [
        (
            "a",
            "2026-12-01T09:00:00Z",
            "https://acme.example/Deals",
            "ann@acme.example.com",
            "5",
            0.1,
        ),
        (
            "b",
            "2026-12-05T09:00:00Z",
            "https://beta.example/",
            "bob@beta.example.com",
            "120.50",
            0.5,
        ),
        ("c", "2026-12-09T09:00:00Z", "https://acme.example/x", "cy@corp.example.com", "40", 0.25),
    ]
    for name, closes, site, contact, amount, share in rows:
        await _write(
            agg,
            project,
            name=name,
            closes=closes,
            site=site,
            contact=contact,
            value={"amount": amount},
            share=share,
        )
    return project


async def _names(agg: AggregatorService, project: str, **kwargs: Any) -> list[str]:
    found = await record_reads.find_records(
        agg, project, "Deal", fields=["name"], limit=50, **kwargs
    )
    return [row["name"] for row in found["items"]]


@pytest.mark.parametrize(
    ("field", "op", "value", "names"),
    [
        ("closes", "gte", "2026-12-05T10:00:00+01:00", ["b", "c"]),
        ("closes", "lt", "2026-12-05T09:00:00Z", ["a"]),
        ("site", "contains", "ACME", ["a", "c"]),
        ("site", "eq", "https://beta.example/", ["b"]),
        ("contact", "contains", "acme", ["a"]),
        ("value", "gt", "39.99", ["b", "c"]),
        ("value", "lte", 5, ["a"]),
        ("share", "gte", 0.25, ["b", "c"]),
    ],
)
async def test_filters_on_the_new_kinds(
    agg: AggregatorService, field: str, op: str, value: Any, names: list[str]
) -> None:
    project = await _seed(agg)
    filters = [RecordFilter(field=field, op=op, value=value)]  # type: ignore[arg-type]
    assert sorted(await _names(agg, project, filters=filters)) == names


@pytest.mark.parametrize(
    ("order_by", "names"),
    [("value", ["a", "c", "b"]), ("closes", ["a", "b", "c"]), ("share", ["a", "c", "b"])],
)
async def test_sorts_on_the_new_kinds(
    agg: AggregatorService, order_by: str, names: list[str]
) -> None:
    project = await _seed(agg)
    assert await _names(agg, project, order_by=order_by) == names
    assert await _names(agg, project, order_by=order_by, order="desc") == names[::-1]


async def test_money_without_a_fixed_currency_cannot_be_filtered_or_sorted(
    agg: AggregatorService,
) -> None:
    project = await _seed(agg)
    for kwargs in (
        {"filters": [RecordFilter(field="any_value", op="gt", value=1)]},
        {"order_by": "any_value"},
    ):
        with pytest.raises(RecordValidationError) as caught:
            await _names(agg, project, **kwargs)
        assert caught.value.details["errors"][0]["rule"] == "filter_needs_currency"


@pytest.mark.parametrize(
    ("field", "op", "value"),
    [
        ("closes", "contains", "2026"),
        ("closes", "eq", "2026-12-05 09:00"),
        ("value", "eq", "12,50"),
        ("share", "eq", "25%"),
    ],
)
async def test_a_filter_the_field_cannot_match_is_refused(
    agg: AggregatorService, field: str, op: str, value: Any
) -> None:
    project = await _seed(agg)
    with pytest.raises(RecordValidationError):
        await _names(agg, project, filters=[RecordFilter(field=field, op=op, value=value)])  # type: ignore[arg-type]


async def test_text_search_reads_web_addresses_and_emails(agg: AggregatorService) -> None:
    project = await _seed(agg)
    assert await _names(agg, project, q="corp.example") == ["c"]


async def test_fixing_a_currency_on_a_type_is_a_breaking_change(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Sales")).id)
    loose = replace(DEAL, mode="report")
    row = await record_types.define_type(agg, project, loose, author=AUTHOR)
    await _write(agg, project, name="a", any_value={"amount": "1", "currency": "GBP"})
    fixed = replace(
        loose,
        fields=tuple(
            replace(f, currency="USD") if f.name == "any_value" else f for f in loose.fields
        ),
    )
    with pytest.raises(ConflictError, match="1 record"):
        await record_types.edit_type(agg, row["id"], fixed, author=AUTHOR)
