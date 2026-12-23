"""Follow-ups from the review: archived types, atomic type writes, previews, one error shape."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef, normalize_key
from notesmcp.services import record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.records_shapes import book_types, job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _jobs(agg: AggregatorService, name: str = "Jobs") -> str:
    project = str((await agg.create_project(name)).id)
    for type_name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types()[type_name], author=AUTHOR)
    return project


async def _write(
    agg: AggregatorService, project: str, type_name: str, values: dict[str, Any], **kw: Any
) -> records.WriteResult:
    return await records.write_record(agg, project, type_name, values, author=AUTHOR, **kw)


async def test_archiving_a_type_does_not_block_editing_a_type_that_references_it(
    agg: AggregatorService,
) -> None:
    project = await _jobs(agg)
    company = await record_types.require_type(agg, project, "Company")
    contact = await record_types.require_type(agg, project, "Contact")
    # Archived before archiving a type others point at was refused.
    await agg.cache.records.set_record_type_archived(company.row["id"], True)
    wider = replace(
        contact.definition, fields=(*contact.definition.fields, FieldDef("phone", FieldKind.TEXT))
    )
    edited = await record_types.edit_type(agg, contact.row["id"], wider, author=AUTHOR)
    assert edited["version"] == 2


async def test_a_new_reference_to_an_archived_type_is_still_refused(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    company = await record_types.require_type(agg, project, "Company")
    await agg.cache.records.set_record_type_archived(company.row["id"], True)
    pointer = RecordTypeDef(
        name="Pointer",
        purpose="",
        fields=(FieldDef("c", FieldKind.REFERENCE, target_type="Company"),),
    )
    with pytest.raises(RecordValidationError) as raised:
        await record_types.define_type(agg, project, pointer, author=AUTHOR)
    assert raised.value.errors[0]["rule"] == "unknown_target_type"


async def test_a_type_is_not_left_half_created_when_its_history_row_fails(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = str((await agg.create_project("Atomic")).id)

    async def boom(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("history write failed")

    monkeypatch.setattr(agg.cache.records, "_write_type_version", boom)
    with pytest.raises(RuntimeError):
        await record_types.define_type(agg, project, job_types()["Company"], author=AUTHOR)
    assert await agg.cache.records.list_record_types(project, include_archived=True) == []


async def test_previews_and_counts_ignore_archived_referrers_but_a_delete_is_still_blocked(
    agg: AggregatorService,
) -> None:
    project = await _jobs(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"})).record["id"]
    keep = await _write(agg, project, "Job", {"title": "Keep", "company": company})
    gone = await _write(agg, project, "Job", {"title": "Gone", "company": company})
    await records.archive_record(agg, gone.record["id"], True)
    found = await record_reads.find_records(
        agg, project, "Company", record_id=company, include=["referenced_by"]
    )
    (entry,) = found["items"][0]["referenced_by"]
    assert (entry["count"], entry["preview"]) == (1, ["Keep"])
    await records.archive_record(agg, keep.record["id"], True)
    with pytest.raises(ConflictError):
        await records.delete_record(agg, company)


async def _shortlist(agg: AggregatorService, project: str) -> None:
    shortlist = RecordTypeDef(
        name="Shortlist",
        purpose="",
        fields=(
            FieldDef("label", FieldKind.TEXT, required=True),
            FieldDef(
                "companies",
                FieldKind.LIST,
                item=FieldDef("item", FieldKind.REFERENCE, target_type="Company"),
            ),
        ),
        summary_fields=("label",),
        mode="enforce",
    )
    await record_types.define_type(agg, project, shortlist, author=AUTHOR)


async def test_a_list_of_references_expands_and_shows_titles_in_rows(
    agg: AggregatorService,
) -> None:
    project = await _jobs(agg)
    await _shortlist(agg, project)
    ids = [(await _write(agg, project, "Company", {"name": n})).record["id"] for n in ("A", "B")]
    await _write(agg, project, "Shortlist", {"label": "top", "companies": ids})
    found = await record_reads.find_records(
        agg, project, "Shortlist", fields=["label", "companies"], include=["companies"]
    )
    row = found["items"][0]
    assert row["companies"] == {"count": 2, "preview": ["A", "B"]}
    assert [c["name"] for c in row["related"]["companies"]] == ["A", "B"]


async def _rules(call: Any) -> list[str]:
    with pytest.raises(RecordValidationError) as raised:
        await call
    return [e["rule"] for e in raised.value.errors]


async def test_every_input_error_uses_the_one_error_shape(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    company = (await _write(agg, project, "Company", {"name": "G"})).record["id"]
    note = str((await agg.add_item(title="n")).id)
    huge = {"name": "x" * 70_000}
    assert await _rules(_write(agg, project, "Company", huge)) == ["too_large"]
    assert await _rules(_write(agg, project, "Company", {"website": "x"}, upsert=True)) == [
        "key_required"
    ]
    find = record_reads.find_records
    assert await _rules(find(agg, project, "Job", cursor="garbage")) == ["invalid_cursor"]
    assert await _rules(find(agg, project, "Job", limit=0)) == ["invalid_limit"]
    assert await _rules(find(agg, project, "Job", include=["title"])) == ["invalid_include"]
    assert await _rules(find(agg, project, "Job", order_by="nope")) == ["unknown_field"]
    assert await _rules(find(agg, project, "Job", order="down")) == ["invalid_order"]
    bad_op = [RecordFilter("status", "like", "x")]
    assert await _rules(find(agg, project, "Job", filters=bad_op)) == ["invalid_operator"]
    bad_value = [RecordFilter("status", "eq", {"a": 1})]
    assert await _rules(find(agg, project, "Job", filters=bad_value)) == ["invalid_value"]
    assert await _rules(records.link_record(agg, company, note, "friends_with")) == [
        "invalid_link_type"
    ]


async def test_an_unknown_filter_error_names_the_field_and_lists_the_valid_ones(
    agg: AggregatorService,
) -> None:
    project = await _jobs(agg)
    with pytest.raises(RecordValidationError) as raised:
        await record_reads.find_records(
            agg, project, "Job", filters=[RecordFilter("colour", "eq", "red")]
        )
    error = raised.value.errors[0]
    assert (error["path"], error["rule"], error["received"]) == (
        "filters[0].field",
        "unknown_field",
        "colour",
    )
    assert "status" in error["options"] and "colour" in raised.value.reason


async def test_a_deeply_nested_value_is_refused_not_a_crash(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    deep: dict[str, Any] = {}
    cursor = deep
    for _ in range(150_000):
        cursor["x"] = {}
        cursor = cursor["x"]
    assert await _rules(_write(agg, project, "Company", {"name": "G", "extra": deep})) == [
        "too_large"
    ]


async def test_the_compiled_model_cache_is_bounded(agg: AggregatorService) -> None:
    for index in range(record_types.MAX_CACHED_MODELS + 20):
        record_types.remember_model((f"type{index}", 1), object())  # type: ignore[arg-type]
    assert len(record_types._MODELS) <= record_types.MAX_CACHED_MODELS


def test_the_key_separator_inside_text_cannot_make_two_keys_equal() -> None:
    two = RecordTypeDef(
        name="T",
        purpose="",
        fields=(
            FieldDef("a", FieldKind.TEXT, required=True),
            FieldDef("b", FieldKind.TEXT, required=True),
        ),
        key_fields=("a", "b"),
    )
    assert normalize_key(two, {"a": "x\x1fy", "b": "z"}) != normalize_key(
        two, {"a": "x", "b": "y\x1fz"}
    )
    assert normalize_key(two, {"a": "x%1Fy", "b": "z"}) != normalize_key(
        two, {"a": "x\x1fy", "b": "z"}
    )


async def test_a_cursor_only_works_for_the_query_that_made_it(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    company = (await _write(agg, project, "Company", {"name": "G"})).record["id"]
    for index in range(3):
        await _write(agg, project, "Job", {"title": f"t{index}", "company": company})
    first = await record_reads.find_records(agg, project, "Job", limit=1)
    assert first["next_cursor"] is not None and first["limit"] == 1
    other = [RecordFilter("status", "eq", "applied")]
    assert await _rules(
        record_reads.find_records(agg, project, "Job", filters=other, cursor=first["next_cursor"])
    ) == ["invalid_cursor"]
    again = await record_reads.find_records(
        agg, project, "Job", limit=1, cursor=first["next_cursor"]
    )
    assert len(again["items"]) == 1


async def test_a_reference_repeated_in_a_list_is_looked_up_once(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _jobs(agg)
    await _shortlist(agg, project)
    company = (await _write(agg, project, "Company", {"name": "G"})).record["id"]
    seen: list[str] = []
    real = agg.cache.records.get_records_by_ids

    async def counting(record_ids: Any) -> Any:
        seen.extend(record_ids)
        return await real(record_ids)

    monkeypatch.setattr(agg.cache.records, "get_records_by_ids", counting)
    await _write(agg, project, "Shortlist", {"label": "x", "companies": [company] * 40})
    assert seen.count(company) == 1


async def test_a_key_change_reads_the_types_records_once(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _jobs(agg)
    for n in range(3):
        await _write(agg, project, "Company", {"name": f"Acme {n}", "website": f"https://{n}.io"})
    company = await record_types.require_type(agg, project, "Company")
    real = agg.cache.records.page_type_records
    reads: list[str] = []

    async def spy(type_id: str, **kw: Any) -> Any:
        reads.append(type_id)
        return await real(type_id, **kw)

    monkeypatch.setattr(agg.cache.records, "page_type_records", spy)
    fields = tuple(
        replace(f, required=True) if f.name == "website" else f for f in company.definition.fields
    )
    rekeyed = replace(company.definition, fields=fields, key_fields=("website",))
    await record_types.edit_type(
        agg, company.row["id"], rekeyed, author=AUTHOR, confirm_breaking=True
    )
    assert reads == [company.row["id"]]


@pytest.mark.parametrize(
    ("type_name", "field", "value", "expected"),
    [
        ("Book", "year", "1965", "a number"),
        ("Book", "year", True, "a number"),
        ("Job", "title", 5, "text"),
        ("Job", "applied_on", 20260101, "a date"),
        # Compared as text, these would order wrongly or match nothing.
        ("Job", "applied_on", "Dec 5", "a date"),
        ("Job", "applied_on", "2026-1-5", "a date"),
        ("Job", "status", "hired", "one of: applied, interview, offer, rejected"),
        ("Job", "company", 7, "a record id"),
    ],
)
async def test_a_filter_value_of_the_wrong_kind_is_refused_not_matched_against(
    agg: AggregatorService, type_name: str, field: str, value: Any, expected: str
) -> None:
    project = await _jobs(agg)
    await record_types.define_type(agg, project, book_types()["Author"], author=AUTHOR)
    await record_types.define_type(agg, project, book_types()["Tag"], author=AUTHOR)
    await record_types.define_type(agg, project, book_types()["Book"], author=AUTHOR)
    with pytest.raises(RecordValidationError) as raised:
        await record_reads.find_records(
            agg, project, type_name, filters=[RecordFilter(field, "eq", value)]
        )
    [error] = raised.value.errors
    assert (error["path"], error["rule"]) == ("filters[0].value", "invalid_value")
    assert error["expected"] == expected


async def test_a_filter_value_of_the_right_kind_still_matches(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    company = (await _write(agg, project, "Company", {"name": "G"})).record["id"]
    await _write(agg, project, "Job", {"title": "Dev", "company": company, "status": "offer"})
    found = await record_reads.find_records(
        agg, project, "Job", filters=[RecordFilter("status", "eq", "offer")]
    )
    assert found["total"] == 1


async def test_a_type_another_type_points_at_cannot_be_archived(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    company = await record_types.require_type(agg, project, "Company")
    with pytest.raises(ConflictError) as raised:
        await record_types.archive_type(agg, company.row["id"])
    assert "Contact.company" in str(raised.value) and "Job.company" in str(raised.value)
    assert {(r["type"], r["field"]) for r in raised.value.details()["referrers"]} == {
        ("Contact", "company"),
        ("Job", "company"),
    }
    assert await record_types.require_type(agg, project, "Company")


async def test_a_type_nothing_points_at_archives(agg: AggregatorService) -> None:
    project = await _jobs(agg)
    job = await record_types.require_type(agg, project, "Job")
    assert (await record_types.archive_type(agg, job.row["id"]))["archived"]


async def test_a_record_of_an_archived_type_cannot_be_referenced_through_its_old_name(
    agg: AggregatorService,
) -> None:
    project = await _jobs(agg)
    old = await record_types.require_type(agg, project, "Company")
    stale = (await _write(agg, project, "Company", {"name": "Old Co"})).record["id"]
    await agg.cache.records.set_record_type_archived(old.row["id"], True)
    await record_types.define_type(agg, project, job_types()["Company"], author=AUTHOR)
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "Role", "company": stale})
    (error,) = raised.value.errors
    assert (error["path"], error["rule"]) == ("company", "reference_wrong_type")
    assert error["received"] == "Company (archived type)"
