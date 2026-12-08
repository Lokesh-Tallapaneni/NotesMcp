"""Finding records by the words in their text fields."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import RecordValidationError
from notesmcp.services import record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService) -> str:
    project = str((await agg.create_project("Search")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types()[name], author="t")
    rows = [
        {"name": "Google", "website": "g.co", "notes": "Interviewed twice in Mountain View"},
        {"name": "Stripe", "notes": "Remote first payments company"},
        {"name": "Acme", "website": "acme.test"},
    ]
    for values in rows:
        await records.write_record(agg, project, "Company", values, upsert=True, author="t")
    return project


async def _names(agg: AggregatorService, project: str, **kwargs: object) -> list[str]:
    found = await record_reads.find_records(agg, project, "Company", **kwargs)  # type: ignore[arg-type]
    return [row["name"] for row in found["items"]]


async def test_q_matches_words_in_any_text_field_ignoring_case(agg: AggregatorService) -> None:
    project = await _project(agg)
    assert await _names(agg, project, q="MOUNTAIN") == ["Google"]
    assert await _names(agg, project, q="payments") == ["Stripe"]
    assert await _names(agg, project, q="acme.test") == ["Acme"]


async def test_q_finds_nothing_when_no_text_matches(agg: AggregatorService) -> None:
    project = await _project(agg)
    found = await record_reads.find_records(agg, project, "Company", q="zebra")
    assert (found["total"], found["items"]) == (0, [])


async def test_q_combines_with_filters_and_paging(agg: AggregatorService) -> None:
    project = await _project(agg)
    both = await _names(agg, project, q="o", filters=[RecordFilter("name", "contains", "goo")])
    assert both == ["Google"]
    first = await record_reads.find_records(agg, project, "Company", q="e", limit=1)
    assert first["total"] >= 2 and first["next_cursor"] is not None
    with pytest.raises(RecordValidationError):
        await record_reads.find_records(
            agg, project, "Company", q="zebra", cursor=first["next_cursor"], limit=1
        )


async def test_a_blank_q_searches_nothing_extra(agg: AggregatorService) -> None:
    project = await _project(agg)
    assert sorted(await _names(agg, project, q="   ")) == ["Acme", "Google", "Stripe"]


async def test_q_ignores_references_and_non_text_fields(agg: AggregatorService) -> None:
    project = await _project(agg)
    company = (await record_reads.find_records(agg, project, "Company", q="Stripe"))["items"][0]
    await records.write_record(
        agg, project, "Job", {"title": "Engineer", "company": company["id"]}, author="t"
    )
    assert (await record_reads.find_records(agg, project, "Job", q=company["id"]))["total"] == 0
    assert (await record_reads.find_records(agg, project, "Job", q="engineer"))["total"] == 1


@pytest.mark.parametrize(
    ("q", "names"),
    [
        # The words item search understands; they were matched as the words "or" and "not".
        ("google OR stripe", ["Google", "Stripe"]),
        ("company NOT remote", []),
        ("payments NOT google", ["Stripe"]),
        ("Mountain OR zebra", ["Google"]),
        # A leading NOT stays a word, so a search never turns into its opposite.
        ("NOT google", []),
        # Lower-case words are words.
        ("remote or", []),
    ],
)
async def test_q_reads_or_and_not_as_item_search_does(
    agg: AggregatorService, q: str, names: list[str]
) -> None:
    project = await _project(agg)
    assert sorted(await _names(agg, project, q=q)) == names


async def test_a_contains_filter_ignores_case_in_every_script(agg: AggregatorService) -> None:
    # It folded ASCII only, so "zürich" missed "ZÜRICH".
    project = await _project(agg)
    await records.write_record(agg, project, "Company", {"name": "ZÜRICH Ölwerke"}, author="t")
    found = await _names(agg, project, filters=[RecordFilter("name", "contains", "zürich")])
    assert found == ["ZÜRICH Ölwerke"]
