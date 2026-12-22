"""Review fixes: list references, lost updates, key changes, filter values and the read cap."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, RecordValidationError, ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService, name: str = "P") -> str:
    return str((await agg.create_project(name)).id)


async def _define(agg: AggregatorService, project: str, type_def: RecordTypeDef) -> None:
    await record_types.define_type(agg, project, type_def, author=AUTHOR)


async def _write(
    agg: AggregatorService, project: str, type_name: str, values: dict[str, Any], **kwargs: Any
) -> records.WriteResult:
    return await records.write_record(agg, project, type_name, values, author=AUTHOR, **kwargs)


async def test_a_list_of_references_checks_the_target_type(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define(agg, project, job_types()["Company"])
    await _define(agg, project, job_types()["Contact"])
    shortlist = RecordTypeDef(
        name="Shortlist",
        purpose="",
        fields=(
            FieldDef(
                "companies",
                FieldKind.LIST,
                item=FieldDef("item", FieldKind.REFERENCE, target_type="Company"),
            ),
        ),
        mode="enforce",
    )
    await _define(agg, project, shortlist)
    company = (await _write(agg, project, "Company", {"name": "Google"})).record["id"]
    contact = (await _write(agg, project, "Contact", {"name": "Priya"})).record["id"]
    assert (await _write(agg, project, "Shortlist", {"companies": [company]})).created
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Shortlist", {"companies": [company, contact]})
    error = raised.value.errors[0]
    assert (error["path"], error["rule"], error["expected"]) == (
        "companies[1]",
        "reference_wrong_type",
        "Company",
    )


async def _loose(agg: AggregatorService) -> str:
    project = await _project(agg, "Loose")
    loose = RecordTypeDef(
        name="Loose",
        purpose="",
        fields=(FieldDef("a", FieldKind.TEXT), FieldDef("b", FieldKind.TEXT)),
        mode="enforce",
    )
    await _define(agg, project, loose)
    return project


async def test_concurrent_patches_by_id_do_not_lose_updates(agg: AggregatorService) -> None:
    project = await _loose(agg)
    made = await _write(agg, project, "Loose", {"a": "0"})
    record_id = made.record["id"]
    await asyncio.gather(
        *[
            call
            for _ in range(4)
            for call in (
                _write(agg, project, "Loose", {"a": "1"}, record_id=record_id),
                _write(agg, project, "Loose", {"b": "2"}, record_id=record_id),
            )
        ]
    )
    stored = await agg.cache.records.get_record(record_id)
    assert stored is not None and stored["data"] == {"a": "1", "b": "2"}


async def test_a_delete_cannot_leave_a_dangling_reference(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define(agg, project, job_types()["Company"])
    await _define(agg, project, job_types()["Contact"])
    await _define(agg, project, job_types()["Job"])
    for index in range(5):
        company = (await _write(agg, project, "Company", {"name": f"Co {index}"})).record["id"]
        outcomes = await asyncio.gather(
            records.delete_record(agg, company),
            _write(agg, project, "Job", {"title": f"t{index}", "company": company}),
            return_exceptions=True,
        )
        job = outcomes[1]
        if isinstance(job, records.WriteResult):
            assert await agg.cache.records.get_record(company) is not None


def _keyed() -> RecordTypeDef:
    return RecordTypeDef(
        name="Keyed",
        purpose="",
        fields=(
            FieldDef("a", FieldKind.TEXT, required=True),
            FieldDef("b", FieldKind.TEXT, required=True),
        ),
        key_fields=("a",),
        mode="enforce",
    )


async def test_changing_the_key_rebuilds_the_keys_of_existing_records(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    await _define(agg, project, _keyed())
    first = await _write(agg, project, "Keyed", {"a": "x", "b": "1"}, upsert=True)
    await _write(agg, project, "Keyed", {"a": "y", "b": "2"}, upsert=True)
    row = (await record_types.require_type(agg, project, "Keyed")).row
    rekeyed = replace(_keyed(), key_fields=("b",))
    await record_types.edit_type(agg, row["id"], rekeyed, author=AUTHOR)
    again = await _write(agg, project, "Keyed", {"a": "z", "b": "1"}, upsert=True)
    assert again.created is False and again.record["id"] == first.record["id"]
    assert again.record["data"] == {"a": "z", "b": "1"}


async def test_a_key_change_that_would_make_two_records_clash_is_refused(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    await _define(agg, project, _keyed())
    one = await _write(agg, project, "Keyed", {"a": "x", "b": "same"}, upsert=True)
    two = await _write(agg, project, "Keyed", {"a": "y", "b": "same"}, upsert=True)
    row = (await record_types.require_type(agg, project, "Keyed")).row
    with pytest.raises(ConflictError) as raised:
        await record_types.edit_type(
            agg, row["id"], replace(_keyed(), key_fields=("b",)), author=AUTHOR
        )
    # Named by the titles a list shows; the ids go to details for a client to link.
    assert "'x' and 'y'" in str(raised.value) and one.record["id"] not in str(raised.value)
    assert raised.value.details() == {"record_ids": [one.record["id"], two.record["id"]]}
    assert (await record_types.require_type(agg, project, "Keyed")).row["version"] == 1


@pytest.mark.parametrize("value", [{"a": 1}, ["x"], None])
async def test_a_filter_value_must_be_a_single_value(agg: AggregatorService, value: Any) -> None:
    project = await _loose(agg)
    with pytest.raises(ValidationError) as raised:
        await record_reads.find_records(
            agg, project, "Loose", filters=[RecordFilter("a", "eq", value)]
        )
    assert raised.value.field == "filters[0].value"


async def test_a_large_record_can_be_read_back_by_id(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define(agg, project, job_types()["Company"])
    big = "n" * 30_000
    made = await _write(agg, project, "Company", {"name": "Google", "notes": big})
    found = await record_reads.find_records(agg, project, "Company", record_id=made.record["id"])
    assert "error" not in found and found["items"][0]["notes"] == big


async def test_the_cap_counts_real_characters_not_escaped_ones(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define(agg, project, job_types()["Company"])
    for index in range(3):
        await _write(agg, project, "Company", {"name": f"తెలుగు {index} " * 15})
    agg.settings.records_max_response_chars = 1_500
    found = await record_reads.find_records(agg, project, "Company")
    assert (
        "error" not in found
        and len(found["items"]) == 3
        and found["next_cursor"] is None
        and "shown" not in found
    )
