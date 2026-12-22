"""Writing records: validation, references, the unique key, upsert, deletes and item links."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import (
    ConflictError,
    NotFoundError,
    RecordValidationError,
    ValidationError,
)
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_types, records
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _jobs_project(agg: AggregatorService, name: str = "Jobs") -> str:
    project = str((await agg.create_project(name)).id)
    for type_name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types()[type_name], author=AUTHOR)
    return project


async def _write(
    agg: AggregatorService, project: str, type_name: str, values: dict[str, Any], **kwargs: Any
) -> records.WriteResult:
    return await records.write_record(agg, project, type_name, values, author=AUTHOR, **kwargs)


async def _company(agg: AggregatorService, project: str, name: str = "Google") -> str:
    return str((await _write(agg, project, "Company", {"name": name}, upsert=True)).record["id"])


async def _total(agg: AggregatorService, project: str, type_name: str) -> int:
    handle = await record_types.require_type(agg, project, type_name)
    _, total = await agg.cache.records.list_records(
        handle.row["id"], filters=[], sort=None, limit=1, offset=0, include_archived=True
    )
    return total


async def test_create_valid_job_returns_record_and_created_true(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    result = await _write(agg, project, "Job", {"title": "Backend Engineer", "company": company})
    assert result.created is True and result.violations == ()
    assert result.record["data"]["status"] == "applied"
    assert result.record["data"]["company"] == company


async def test_enforce_mode_rejects_invalid_and_saves_nothing(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "t", "company": company, "status": "maybe"})
    assert raised.value.errors[0]["rule"] == "one_of"
    assert await _total(agg, project, "Job") == 0


async def _loose_project(agg: AggregatorService, mode: str) -> str:
    project = str((await agg.create_project(f"Loose {mode}")).id)
    loose = RecordTypeDef(
        name="Loose",
        purpose="",
        fields=(FieldDef("n", FieldKind.NUMBER, minimum=0), FieldDef("tag", FieldKind.TEXT)),
        mode=mode,  # type: ignore[arg-type]
    )
    await record_types.define_type(agg, project, loose, author=AUTHOR)
    return project


async def test_report_mode_saves_invalid_and_returns_violations(agg: AggregatorService) -> None:
    project = await _loose_project(agg, "report")
    result = await _write(agg, project, "Loose", {"n": -1})
    assert result.created is True
    assert [v["rule"] for v in result.violations] == ["minimum"]
    assert result.record["data"] == {"n": -1}


async def test_unknown_field_is_rejected_in_both_modes(agg: AggregatorService) -> None:
    for mode in ("enforce", "report"):
        project = await _loose_project(agg, mode)
        with pytest.raises(RecordValidationError) as raised:
            await _write(agg, project, "Loose", {"n": 1, "colour": "red"})
        assert raised.value.errors[0]["rule"] == "unknown_field"
        assert await _total(agg, project, "Loose") == 0


async def test_a_null_clears_an_optional_field_on_update(agg: AggregatorService) -> None:
    project = await _loose_project(agg, "enforce")
    made = await _write(agg, project, "Loose", {"n": 1, "tag": "x"})
    changed = await _write(agg, project, "Loose", {"tag": None}, record_id=made.record["id"])
    assert changed.record["data"] == {"n": 1}


async def test_reference_to_missing_record_is_refused_in_report_mode_too(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    job = await record_types.require_type(agg, project, "Job")
    await record_types.edit_type(
        agg, job.row["id"], replace(job.definition, mode="report"), author=AUTHOR
    )
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "t", "company": "01MISSING"})
    assert (raised.value.errors[0]["path"], raised.value.errors[0]["rule"]) == (
        "company",
        "reference_not_found",
    )


async def test_reference_to_wrong_type_is_refused(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    contact = (await _write(agg, project, "Contact", {"name": "Priya"})).record["id"]
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "t", "company": contact})
    error = raised.value.errors[0]
    assert (error["rule"], error["expected"], error["received"]) == (
        "reference_wrong_type",
        "Company",
        "Contact",
    )


async def test_reference_to_another_projects_record_is_refused(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    other = await _jobs_project(agg, "Other")
    foreign = await _company(agg, other, "Elsewhere")
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "t", "company": foreign})
    assert raised.value.errors[0]["rule"] == "reference_not_found"


async def test_a_list_of_references_is_checked_item_by_item(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    contact = (await _write(agg, project, "Contact", {"name": "Priya"})).record["id"]
    ok = await _write(
        agg, project, "Job", {"title": "t", "company": company, "contacts": [contact]}
    )
    assert ok.record["data"]["contacts"] == [contact]
    with pytest.raises(RecordValidationError) as raised:
        await _write(
            agg, project, "Job", {"title": "u", "company": company, "contacts": [contact, "nope"]}
        )
    assert raised.value.errors[0]["path"] == "contacts[1]"


async def test_upsert_creates_then_returns_the_same_record_for_the_same_key(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    first = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    second = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    assert (first.created, second.created) == (True, False)
    assert first.record["id"] == second.record["id"]
    assert await _total(agg, project, "Company") == 1


async def test_upsert_with_different_case_and_spaces_hits_the_same_record(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    first = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    second = await _write(agg, project, "Company", {"name": "  GOOGLE "}, upsert=True)
    assert second.created is False and second.record["id"] == first.record["id"]
    assert second.record["data"]["name"] == "Google"


async def test_an_upsert_keeps_the_stored_key_values_but_still_merges_the_rest(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    again = await _write(
        agg, project, "Company", {"name": "google", "website": "g.co"}, upsert=True
    )
    assert again.record["data"] == {"name": "Google", "website": "g.co"}


async def test_an_update_by_id_can_still_change_a_key_value(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    made = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    renamed = await _write(
        agg, project, "Company", {"name": "Alphabet"}, record_id=made.record["id"]
    )
    assert renamed.record["data"]["name"] == "Alphabet"
    again = await _write(agg, project, "Company", {"name": "alphabet"}, upsert=True)
    assert again.created is False and again.record["id"] == made.record["id"]


async def test_upsert_merges_new_values_into_the_existing_record(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    await _write(agg, project, "Company", {"name": "Google", "website": "g.co"}, upsert=True)
    again = await _write(agg, project, "Company", {"name": "Google", "notes": "hi"}, upsert=True)
    assert again.record["data"] == {"name": "Google", "website": "g.co", "notes": "hi"}


async def test_upsert_with_no_change_does_not_touch_updated_at(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    first = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    again = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    assert again.created is False
    assert again.record["updated_at"] == first.record["updated_at"]


async def test_upsert_needs_a_key(agg: AggregatorService) -> None:
    project = await _loose_project(agg, "enforce")
    with pytest.raises(ValidationError, match="key"):
        await _write(agg, project, "Loose", {"n": 1}, upsert=True)
    jobs = await _jobs_project(agg, "J2")
    with pytest.raises(ValidationError, match="key"):
        await _write(agg, jobs, "Company", {"website": "x"}, upsert=True)


async def test_plain_create_on_an_existing_key_is_a_conflict_naming_the_record(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    first = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    with pytest.raises(ConflictError) as raised:
        await _write(agg, project, "Company", {"name": "google"})
    # A person reads the title; a client links through details.
    assert "'Google'" in str(raised.value) and first.record["id"] not in str(raised.value)
    assert raised.value.details()["existing_id"] == first.record["id"]


async def test_upsert_onto_an_archived_key_is_a_conflict(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    first = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    await records.archive_record(agg, first.record["id"], True)
    with pytest.raises(ConflictError) as raised:
        await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    assert "Company 'Google' is archived" in str(raised.value)
    assert first.record["id"] not in str(raised.value)
    assert raised.value.details() == {"existing_id": first.record["id"]}


async def test_concurrent_upserts_on_one_key_leave_one_record(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    results = await asyncio.gather(
        *[_write(agg, project, "Company", {"name": "Google"}, upsert=True) for _ in range(8)]
    )
    assert len({r.record["id"] for r in results}) == 1
    assert sum(1 for r in results if r.created) == 1
    assert await _total(agg, project, "Company") == 1


async def test_an_oversized_record_is_refused_with_the_limit_named(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    huge = {"title": "t", "company": company, "tags": ["x"] * 20_000}
    with pytest.raises(ValidationError, match=str(limits.MAX_RECORD_BYTES)):
        await _write(agg, project, "Job", huge)
    assert await _total(agg, project, "Job") == 0


async def test_update_by_id_revalidates_the_whole_record(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    job_type = await record_types.require_type(agg, project, "Job")
    company = await _company(agg, project)
    stored = await agg.cache.records.insert_record(
        type_id=job_type.row["id"],
        project_id=project,
        data_json=json.dumps({"title": "t", "company": company, "status": "stale-status"}),
        key_norm=None,
        author=AUTHOR,
        validated_version=1,
    )
    with pytest.raises(RecordValidationError) as raised:
        await _write(agg, project, "Job", {"title": "new title"}, record_id=stored["id"])
    assert [e["path"] for e in raised.value.errors] == ["status"]


async def test_update_by_id_for_a_missing_or_archived_record(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    with pytest.raises(NotFoundError):
        await _write(agg, project, "Company", {"website": "x"}, record_id="nope")
    made = await _write(agg, project, "Company", {"name": "Google"}, upsert=True)
    await records.archive_record(agg, made.record["id"], True)
    with pytest.raises(ConflictError, match="archived"):
        await _write(agg, project, "Company", {"website": "x"}, record_id=made.record["id"])


async def test_delete_is_blocked_while_referenced_and_names_dependents(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    job = await _write(agg, project, "Job", {"title": "t", "company": company})
    with pytest.raises(ConflictError) as raised:
        await records.delete_record(agg, company)
    assert "Job 't'" in str(raised.value) and job.record["id"] not in str(raised.value)
    assert raised.value.details() == {
        "referrers": [{"id": job.record["id"], "type": "Job", "title": "t", "field": "company"}],
        "total": 1,
    }
    assert await agg.cache.records.get_record(company) is not None


async def test_archive_is_allowed_while_referenced(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    await _write(agg, project, "Job", {"title": "t", "company": company})
    await records.archive_record(agg, company, True)
    assert (await agg.cache.records.get_record(company))["archived"] is True
    again = await _write(agg, project, "Job", {"title": "u", "company": company})
    assert again.created is True


async def test_delete_unreferenced_record_succeeds(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    await records.delete_record(agg, company)
    assert await agg.cache.records.get_record(company) is None


async def test_deleting_a_job_frees_its_company_for_deletion(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    job = await _write(agg, project, "Job", {"title": "t", "company": company})
    await records.delete_record(agg, job.record["id"])
    await records.delete_record(agg, company)


async def test_link_record_to_a_note_and_remove_the_link(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    note = str((await agg.add_item(title="Interview notes")).id)
    await records.link_record(agg, company, note, "related_to")
    links = await agg.cache.records.list_record_item_links(company)
    assert [row["item_id"] for row in links] == [note]
    await records.link_record(agg, company, note, "related_to", remove=True)
    assert await agg.cache.records.list_record_item_links(company) == []


async def test_link_record_to_a_missing_item_is_not_found(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    with pytest.raises(NotFoundError):
        await records.link_record(agg, company, "no-such-item", "related_to")


async def test_link_record_refuses_an_unknown_link_type(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = await _company(agg, project)
    note = str((await agg.add_item(title="n")).id)
    with pytest.raises(ValidationError, match="link_type"):
        await records.link_record(agg, company, note, "friends_with")


INCIDENT = RecordTypeDef(
    name="Incident",
    purpose="Things that broke",
    fields=(
        FieldDef(name="title", kind=FieldKind.TEXT, required=True),
        FieldDef(name="severity", kind=FieldKind.TEXT, required=True),
        FieldDef(name="resolved", kind=FieldKind.BOOLEAN, default=False),
    ),
    mode="report",
)


async def test_a_report_mode_write_with_a_violation_still_gets_its_defaults(
    agg: AggregatorService,
) -> None:
    project = str((await agg.create_project("Ops")).id)
    await record_types.define_type(agg, project, INCIDENT, author=AUTHOR)
    made = await _write(agg, project, "Incident", {"title": "no severity"})
    assert [v["path"] for v in made.violations] == ["severity"]
    assert made.record["data"] == {"title": "no severity", "resolved": False}


async def test_a_default_is_not_forced_over_a_value_the_write_gave(
    agg: AggregatorService,
) -> None:
    project = str((await agg.create_project("Ops")).id)
    await record_types.define_type(agg, project, INCIDENT, author=AUTHOR)
    made = await _write(agg, project, "Incident", {"title": "x", "resolved": "soon"})
    assert made.record["data"]["resolved"] == "soon"
    assert {v["path"] for v in made.violations} == {"severity", "resolved"}


async def test_renaming_a_record_onto_another_key_names_the_record_that_has_it(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    google = await _company(agg, project, "Google")
    stripe = await _company(agg, project, "Stripe")
    with pytest.raises(ConflictError) as caught:
        await _write(agg, project, "Company", {"name": "google"}, record_id=stripe)
    assert caught.value.details()["existing_id"] == google
