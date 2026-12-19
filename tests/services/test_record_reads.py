"""Reading records in small pieces: compact rows, filters, related records, limits, the cap."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import NotFoundError, PageTooLargeError, ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_pages, record_reads, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.records_shapes import book_types, job_types, meeting_type
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _jobs_project(agg: AggregatorService) -> str:
    project = str((await agg.create_project("Jobs")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types()[name], author=AUTHOR)
    return project


async def _write(
    agg: AggregatorService, project: str, type_name: str, values: dict[str, Any], **kwargs: Any
) -> dict[str, Any]:
    result = await records.write_record(
        agg, project, type_name, values, author=AUTHOR, upsert=kwargs.pop("upsert", True), **kwargs
    )
    return result.record


async def _find(agg: AggregatorService, project: str, type_name: str, **kwargs: Any) -> Any:
    return await record_reads.find_records(agg, project, type_name, **kwargs)


async def _job(agg: AggregatorService, project: str, company: str, title: str, **extra: Any) -> str:
    made = await _write(
        agg, project, "Job", {"title": title, "company": company, **extra}, upsert=False
    )
    return str(made["id"])


async def test_default_read_returns_compact_rows_with_total_and_next(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    for index in range(30):
        await _write(agg, project, "Company", {"name": f"Co {index:02d}"})
    first = await _find(agg, project, "Company")
    assert first["total"] == 30 and len(first["items"]) == limits.RECORD_DEFAULT_LIMIT
    assert first["next_cursor"] is not None and first["limit"] == limits.RECORD_DEFAULT_LIMIT
    assert "shown" not in first and "next" not in first
    second = await _find(agg, project, "Company", cursor=first["next_cursor"])
    assert (len(second["items"]), second["next_cursor"]) == (5, None)
    assert "truncated" not in second
    ids = {r["id"] for r in first["items"]} | {r["id"] for r in second["items"]}
    assert len(ids) == 30


async def test_row_contains_only_summary_fields(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    await _write(agg, project, "Company", {"name": "Google", "website": "g.co", "notes": "n"})
    row = (await _find(agg, project, "Company"))["items"][0]
    assert set(row) == {"id", "name"} and row["name"] == "Google"


async def test_reference_summary_shows_the_targets_title(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    await _job(agg, project, company, "Backend Engineer")
    row = (await _find(agg, project, "Job"))["items"][0]
    assert (row["title"], row["company"], row["status"]) == (
        "Backend Engineer",
        "Google",
        "applied",
    )


async def test_a_many_reference_shows_a_count_and_a_short_preview(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    names = [f"P{i}" for i in range(5)]
    contacts = [(await _write(agg, project, "Contact", {"name": n}))["id"] for n in names]
    await _job(agg, project, company, "t", contacts=contacts)
    row = (await _find(agg, project, "Job", fields=["title", "contacts"]))["items"][0]
    assert row["contacts"] == {"count": 5, "preview": ["P0", "P1", "P2"]}


async def test_filters_combine_with_and(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    await _job(agg, project, company, "Backend Engineer")
    await _job(agg, project, company, "Backend Lead", status="interview")
    await _job(agg, project, company, "Frontend Engineer")
    found = await _find(
        agg,
        project,
        "Job",
        filters=[
            RecordFilter("status", "eq", "applied"),
            RecordFilter("title", "contains", "back"),
        ],
    )
    assert [r["title"] for r in found["items"]] == ["Backend Engineer"]


async def test_unknown_filter_field_names_the_field_and_lists_valid_ones(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    with pytest.raises(ValidationError) as raised:
        await _find(agg, project, "Job", filters=[RecordFilter("colour", "eq", "red")])
    assert raised.value.field == "filters[0].field"
    assert "colour" in raised.value.reason and "status" in raised.value.reason


async def test_bad_operator_sort_include_fields_and_cursor_are_refused(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    cases: list[tuple[str, dict[str, Any]]] = [
        ("filters[0].op", {"filters": [RecordFilter("status", "like", "x")]}),
        ("filters[0].op", {"filters": [RecordFilter("applied_on", "contains", "x")]}),
        ("order_by", {"order_by": "nope"}),
        ("order", {"order_by": "status", "order": "down"}),
        ("include", {"include": ["title"]}),
        ("fields", {"fields": ["nope"]}),
        ("cursor", {"cursor": "garbage"}),
        ("limit", {"limit": 0}),
    ]
    for field, kwargs in cases:
        with pytest.raises(ValidationError) as raised:
            await _find(agg, project, "Job", **kwargs)
        assert raised.value.field == field, kwargs


async def test_order_desc_by_a_scalar_field(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Books")).id)
    for name in ("Author", "Tag", "Book"):
        await record_types.define_type(agg, project, book_types()[name], author=AUTHOR)
    for title, year in [("A", 1990), ("B", 2010), ("C", 2000)]:
        await _write(agg, project, "Book", {"title": title, "year": year})
    found = await _find(agg, project, "Book", order_by="year", order="desc")
    assert [r["title"] for r in found["items"]] == ["B", "C", "A"]


async def test_include_expands_a_reference_one_level_with_the_targets_summary(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google", "website": "g.co"}))["id"]
    await _job(agg, project, company, "Backend Engineer")
    row = (await _find(agg, project, "Job", include=["company"]))["items"][0]
    assert row["related"] == {"company": [{"id": company, "name": "Google"}]}


async def test_referenced_by_returns_count_and_a_three_title_preview(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    for index in range(5):
        await _job(agg, project, company, f"Role {index}")
    row = (await _find(agg, project, "Company", include=["referenced_by"]))["items"][0]
    (entry,) = row["referenced_by"]
    assert (entry["type"], entry["field"], entry["count"]) == ("Job", "company", 5)
    assert len(entry["preview"]) == 3


async def test_include_violations_maps_each_broken_row_to_what_it_breaks(
    agg: AggregatorService,
) -> None:
    project = str((await agg.create_project("Jobs")).id)
    for name in ("Company", "Contact", "Job"):
        await record_types.define_type(agg, project, job_types("report")[name], author=AUTHOR)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    good = await _job(agg, project, company, "Backend Engineer")
    broken = str((await _write(agg, project, "Job", {"title": "No company"}, upsert=False))["id"])
    page = await _find(agg, project, "Job", include=["violations"])
    assert set(page["violations"]) == {broken}
    assert [(e["path"], e["rule"]) for e in page["violations"][broken]] == [("company", "required")]
    assert {row["id"] for row in page["items"]} == {good, broken}
    one = await _find(agg, project, "Job", record_id=broken, include=["violations"])
    assert set(one["violations"]) == {broken}
    plain = await _find(agg, project, "Job")
    assert "violations" not in plain


async def test_get_by_id_returns_the_full_record(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    made = await _write(
        agg, project, "Company", {"name": "Google", "website": "g.co", "notes": "n" * 500}
    )
    found = await _find(agg, project, "Company", record_id=made["id"])
    (row,) = found["items"]
    assert found["total"] == 1 and row["website"] == "g.co" and row["notes"] == "n" * 500
    assert row["id"] == made["id"] and "created_at" in row
    with pytest.raises(NotFoundError):
        await _find(agg, project, "Company", record_id="nope")


async def test_archived_records_are_hidden_unless_asked(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    made = await _write(agg, project, "Company", {"name": "Google"})
    await records.archive_record(agg, made["id"], True)
    assert (await _find(agg, project, "Company"))["total"] == 0
    assert (await _find(agg, project, "Company", include_archived=True))["total"] == 1


async def test_long_text_is_clipped_and_flagged(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    await _write(agg, project, "Company", {"name": "Google", "notes": "n" * 500})
    row = (await _find(agg, project, "Company", fields=["name", "notes"]))["items"][0]
    assert len(row["notes"]) <= 201 and row["text_clipped"] == ["notes"]


async def test_limit_is_clamped_to_the_maximum_and_zero_is_refused(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    for index in range(limits.RECORD_MAX_LIMIT + 1):
        await _write(agg, project, "Company", {"name": f"C{index}"})
    found = await _find(agg, project, "Company", limit=500)
    assert len(found["items"]) == limits.RECORD_MAX_LIMIT and found["next_cursor"] is not None


async def test_a_too_large_page_is_refused_and_names_a_fix(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    for index in range(5):
        await _write(agg, project, "Company", {"name": f"Company number {index}"})
    agg.settings.records_max_response_chars = 100
    with pytest.raises(PageTooLargeError) as refused:
        await _find(agg, project, "Company")
    details = refused.value.details()
    assert (details["field"], details["total"], details["cap"]) == ("limit", 5, 100)
    assert "lower the limit" in details["reason"] and "filter" in details["reason"]


async def test_fit_returns_the_rows_that_fit_and_pages_on_from_there(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    for index in range(12):
        await _write(agg, project, "Company", {"name": f"Company number {index:02d}"})
    agg.settings.records_max_response_chars = 400
    with pytest.raises(PageTooLargeError):
        await _find(agg, project, "Company", limit=12)
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        page = await _find(agg, project, "Company", limit=12, cursor=cursor, fit=True)
        assert 0 < len(page["items"]) < 12 and page["total"] == 12
        seen += [row["name"] for row in page["items"]]
        pages += 1
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == [f"Company number {index:02d}" for index in range(12)] and pages > 1


async def test_fit_still_refuses_when_one_record_alone_is_over_the_cap(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    await _write(agg, project, "Company", {"name": "A company with a long name"})
    agg.settings.records_max_response_chars = 20
    with pytest.raises(PageTooLargeError):
        await _find(agg, project, "Company", fit=True)


async def test_many_to_many_reads_work_in_both_directions(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Books")).id)
    for name in ("Author", "Tag", "Book"):
        await record_types.define_type(agg, project, book_types()[name], author=AUTHOR)
    herbert = (await _write(agg, project, "Author", {"name": "Herbert"}))["id"]
    anderson = (await _write(agg, project, "Author", {"name": "Anderson"}))["id"]
    await _write(agg, project, "Book", {"title": "Dune", "authors": [herbert, anderson]})
    await _write(agg, project, "Book", {"title": "House Atreides", "authors": [herbert]})
    book = (
        await _find(
            agg, project, "Book", filters=[RecordFilter("title", "eq", "Dune")], include=["authors"]
        )
    )["items"][0]
    assert [a["name"] for a in book["related"]["authors"]] == ["Herbert", "Anderson"]
    author = (
        await _find(
            agg,
            project,
            "Author",
            filters=[RecordFilter("name", "eq", "Herbert")],
            include=["referenced_by"],
        )
    )["items"][0]
    assert author["referenced_by"][0]["count"] == 2


async def test_flat_meeting_type_lists_without_references(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Meetings")).id)
    await record_types.define_type(agg, project, meeting_type(), author=AUTHOR)
    await _write(
        agg,
        project,
        "Meeting",
        {"title": "Sync", "held_on": "2026-12-01", "attendees": ["ana"]},
        upsert=False,
    )
    found = await _find(agg, project, "Meeting")
    assert found["items"][0]["title"] == "Sync" and found["items"][0]["held_on"] == "2026-12-01"


async def _statements_for_jobs(n: int) -> int:
    from tests.aggregator.test_review_efficiency import _statements

    svc = await _build_aggregator()
    try:
        project = await _jobs_project(svc)
        for index in range(n):
            company = (await _write(svc, project, "Company", {"name": f"Co {index}"}))["id"]
            await _job(svc, project, company, f"Role {index}")
        page: dict[str, Any] = {}

        async def read() -> None:
            page.update(await _find(svc, project, "Job"))

        seen = await _statements(svc, read)
        assert {r["company"] for r in page["items"]} == {f"Co {i}" for i in range(n)}
        return len(seen)
    finally:
        await svc.cache.close()


@pytest.mark.sqlite_only(
    reason="counts statements through SQLite's own connection; the SQL is the same on Postgres"
)
async def test_a_page_reads_its_references_in_one_query() -> None:
    assert await _statements_for_jobs(2) == await _statements_for_jobs(12)


CONTACT = RecordTypeDef(
    name="Contact",
    purpose="People",
    fields=(
        FieldDef("notes", FieldKind.TEXT, long=True),
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("email", FieldKind.TEXT, required=True),
        FieldDef("age", FieldKind.NUMBER),
    ),
)


async def test_a_type_without_summary_fields_lists_its_title_and_required_fields(
    agg: AggregatorService,
) -> None:
    project = str((await agg.create_project("People")).id)
    await record_types.define_type(agg, project, CONTACT, author=AUTHOR)
    made = await _write(
        agg,
        project,
        "Contact",
        {"name": "Priya", "email": "priya@example.com", "age": 3},
        upsert=False,
    )
    found = await _find(agg, project, "Contact")
    assert found["items"] == [{"id": made["id"], "name": "Priya", "email": "priya@example.com"}]
    described = await record_types.describe_type(agg, project, "Contact")
    assert (described["summary_fields"], described["shown_fields"]) == ([], ["name", "email"])


async def test_an_archived_target_is_marked_archived_in_every_reference_shape(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    job = await _job(agg, project, company, "Backend Engineer")
    await records.archive_record(agg, company, True)
    row = (await _find(agg, project, "Job", include=["company"]))["items"][0]
    assert row["company"] == "Google (archived)"
    assert row["related"] == {"company": [{"id": company, "name": "Google", "archived": True}]}
    page = await record_pages.record_page(agg, job)
    assert page["references"]["company"] == [
        {"id": company, "title": "Google", "type": "Company", "archived": True}
    ]


async def test_a_live_target_carries_no_archived_mark(agg: AggregatorService) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    job = await _job(agg, project, company, "Backend Engineer")
    row = (await _find(agg, project, "Job", include=["company"]))["items"][0]
    assert row["company"] == "Google" and "archived" not in row["related"]["company"][0]
    page = await record_pages.record_page(agg, job)
    assert page["references"]["company"][0]["archived"] is False


async def _all_pages(
    agg: AggregatorService, project: str, between: Any, **kwargs: Any
) -> list[str]:
    """Every row id across pages of 2, running ``between`` after the first page."""
    page = await _find(agg, project, "Company", limit=2, **kwargs)
    seen = [r["id"] for r in page["items"]]
    await between(seen)
    while page["next_cursor"]:
        page = await _find(agg, project, "Company", limit=2, cursor=page["next_cursor"], **kwargs)
        seen += [r["id"] for r in page["items"]]
    return seen


async def test_archiving_a_read_record_between_pages_skips_nothing(
    agg: AggregatorService,
) -> None:
    # B-B2 for records: an offset page shifted by one when a row before it left the list.
    project = await _jobs_project(agg)
    made = [
        str((await _write(agg, project, "Company", {"name": f"Co {n}"}))["id"]) for n in range(6)
    ]

    async def archive_first(seen: list[str]) -> None:
        await records.archive_record(agg, seen[0], True)

    assert await _all_pages(agg, project, archive_first) == made


@pytest.mark.parametrize("order", ["asc", "desc"])
async def test_editing_the_sort_field_between_pages_repeats_and_skips_nothing(
    agg: AggregatorService, order: str
) -> None:
    project = await _jobs_project(agg)
    names = ["Ant", "Bee", "Cat", "Dog", "Eel", "Fox"]
    for name in names:
        await _write(agg, project, "Company", {"name": name}, upsert=False)

    async def rename_read_row(seen: list[str]) -> None:
        # A row already read moves to the far end of the order.
        far = "Zzz" if order == "asc" else "Aaa"
        await records.write_record(
            agg, project, "Company", {"name": far}, author=AUTHOR, record_id=seen[0]
        )

    seen = await _all_pages(agg, project, rename_read_row, order_by="name", order=order)
    # Each record once; the moved one may come again at its new place, nothing is skipped.
    assert len(set(seen)) == 6
    assert len(seen) - len(set(seen)) <= 1


async def test_a_sort_with_missing_values_pages_through_every_record(
    agg: AggregatorService,
) -> None:
    project = await _jobs_project(agg)
    for n in range(5):
        values = {"name": f"Co {n}", **({"website": f"w{n}.co"} if n % 2 else {})}
        await _write(agg, project, "Company", values, upsert=False)
    for order in ("asc", "desc"):

        async def nothing(seen: list[str]) -> None:
            return None

        seen = await _all_pages(agg, project, nothing, order_by="website", order=order)
        assert len(seen) == len(set(seen)) == 5


async def _page_queries(agg: AggregatorService, record_id: str) -> tuple[int, Any]:
    db = agg.cache._db
    real = db.query
    count = 0

    def counting(sql: str, params: Any = ()) -> Any:
        nonlocal count
        count += 1
        return real(sql, params)

    db.query = counting  # type: ignore[method-assign]
    try:
        page = await record_pages.record_page(agg, record_id)
    finally:
        db.query = real  # type: ignore[method-assign]
    return count, page


@pytest.mark.parametrize("contacts", [2, 12])
async def test_the_record_page_reads_references_and_links_in_one_go(
    agg: AggregatorService, contacts: int
) -> None:
    project = await _jobs_project(agg)
    company = (await _write(agg, project, "Company", {"name": "Google"}))["id"]
    people = [(await _write(agg, project, "Contact", {"name": f"P{i}"}))["id"] for i in range(2)]
    job = await _job(agg, project, company, "t", contacts=people)
    for n in range(2):
        item = await agg.add_item(title=f"note {n}")
        await agg.cache.records.link_record_item(job, str(item.id), "related")
    few, _ = await _page_queries(agg, job)
    more = [
        (await _write(agg, project, "Contact", {"name": f"Q{i}"}))["id"] for i in range(contacts)
    ]
    big = await _job(agg, project, company, "t3", contacts=[*people, *more])
    for n in range(contacts):
        item = await agg.add_item(title=f"other {n}")
        await agg.cache.records.link_record_item(big, str(item.id), "related")
    many, page = await _page_queries(agg, big)
    assert len(page["references"]["contacts"]) == 2 + contacts
    assert len(page["links"]) == contacts
    assert many == few
