"""Defining, editing and describing record types."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core import limits
from notesmcp.core.errors import ConflictError, NotFoundError, RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_types
from tests.records_shapes import book_types, job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService, name: str = "Jobs") -> str:
    return str((await agg.create_project(name)).id)


async def _define(agg: AggregatorService, project: str, type_def: RecordTypeDef) -> dict[str, Any]:
    return await record_types.define_type(agg, project, type_def, author=AUTHOR)


async def _define_jobs(agg: AggregatorService, project: str) -> dict[str, dict[str, Any]]:
    rows = {}
    for name in ("Company", "Contact", "Job"):
        rows[name] = await _define(agg, project, job_types()[name])
    return rows


async def _add_company(agg: AggregatorService, row: dict[str, Any], data: dict[str, Any]) -> None:
    await agg.cache.records.insert_record(
        type_id=row["id"],
        project_id=row["project_id"],
        data_json=json.dumps(data),
        key_norm=None,
        author=AUTHOR,
        validated_version=1,
    )


def _company(**changes: Any) -> RecordTypeDef:
    return replace(job_types()["Company"], **changes)


async def test_define_type_stores_it_and_new_types_start_in_report_mode(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    plain = RecordTypeDef(
        name="Note", purpose="p", fields=(FieldDef("text", FieldKind.TEXT, required=True),)
    )
    row = await _define(agg, project, plain)
    assert row["mode"] == "report" and row["version"] == 1 and row["name"] == "Note"
    assert RecordTypeDef.from_json(row["schema"]) == plain


async def test_define_type_runs_check_schema_and_raises_record_validation_error(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    bad = RecordTypeDef(
        name="Bad",
        purpose="",
        fields=(FieldDef("a", FieldKind.TEXT), FieldDef("a", FieldKind.TEXT)),
    )
    with pytest.raises(RecordValidationError) as raised:
        await _define(agg, project, bad)
    assert "duplicate_field" in {e["rule"] for e in raised.value.errors}


async def test_define_type_surfaces_a_pattern_the_engine_cannot_run(agg: AggregatorService) -> None:
    project = await _project(agg)
    bad = RecordTypeDef(
        name="Bad", purpose="", fields=(FieldDef("t", FieldKind.TEXT, pattern="(?=a)"),)
    )
    with pytest.raises(RecordValidationError) as raised:
        await _define(agg, project, bad)
    assert raised.value.errors[0]["rule"] == "invalid_pattern"


async def test_define_type_refuses_a_reference_to_a_type_that_does_not_exist(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    with pytest.raises(RecordValidationError) as raised:
        await _define(agg, project, job_types()["Job"])
    assert {e["rule"] for e in raised.value.errors} == {"unknown_target_type"}
    assert {e["path"] for e in raised.value.errors} == {"company", "contacts"}


async def test_a_reference_to_a_type_defined_earlier_is_accepted(agg: AggregatorService) -> None:
    project = await _project(agg)
    rows = await _define_jobs(agg, project)
    assert rows["Job"]["version"] == 1


async def test_a_self_reference_is_accepted(agg: AggregatorService) -> None:
    project = await _project(agg)
    person = RecordTypeDef(
        name="Person",
        purpose="",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True),
            FieldDef("manager", FieldKind.REFERENCE, target_type="Person"),
        ),
    )
    assert (await _define(agg, project, person))["name"] == "Person"


async def test_many_to_many_types_can_be_defined_in_dependency_order(
    agg: AggregatorService,
) -> None:
    project = await _project(agg, "Books")
    for name in ("Author", "Tag", "Book"):
        await _define(agg, project, book_types()[name])
    described = await record_types.describe_types(agg, project)
    assert [t["name"] for t in described["types"]] == ["Author", "Tag", "Book"]


async def test_duplicate_type_name_in_a_project_is_a_conflict(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define(agg, project, _company())
    with pytest.raises(ConflictError):
        await _define(agg, project, _company(name="company"))


async def test_a_project_holds_a_limited_number_of_types(agg: AggregatorService) -> None:
    project = await _project(agg)
    field = (FieldDef("a", FieldKind.TEXT),)
    for index in range(limits.MAX_RECORD_TYPES_PER_PROJECT):
        await _define(agg, project, RecordTypeDef(name=f"T{index}", purpose="", fields=field))
    with pytest.raises(ConflictError, match=str(limits.MAX_RECORD_TYPES_PER_PROJECT)):
        await _define(agg, project, RecordTypeDef(name="One too many", purpose="", fields=field))


async def test_define_type_needs_a_real_project(agg: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await _define(agg, "nope", _company())


async def test_describe_types_level_one_is_short(agg: AggregatorService) -> None:
    project = await _project(agg)
    await _define_jobs(agg, project)
    described = await record_types.describe_types(agg, project)
    job = next(t for t in described["types"] if t["name"] == "Job")
    assert set(job) == {"name", "purpose", "records", "points_to"}
    assert job["points_to"] == ["Company", "Contact"] and job["records"] == 0


async def test_describe_types_level_two_returns_one_type_only(agg: AggregatorService) -> None:
    project = await _project(agg)
    rows = await _define_jobs(agg, project)
    described = await record_types.describe_type(agg, project, "job")
    assert described["id"] == rows["Job"]["id"]
    assert described["name"] == "Job" and described["version"] == 1
    assert described["key_fields"] == ["company", "title"]
    assert described["summary_fields"] == ["title", "company", "status"]
    assert described["mode"] == "enforce"
    assert {f["name"] for f in described["fields"]} >= {"title", "company", "status"}
    assert "types" not in described
    with pytest.raises(NotFoundError):
        await record_types.describe_type(agg, project, "Nope")


async def test_edit_type_breaking_change_needs_confirmation(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="report"))
    await _add_company(agg, row, {"name": "Acme"})
    edited = replace(
        _company(mode="report"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT, required=True)),
    )
    with pytest.raises(ConflictError, match="1 record"):
        await record_types.edit_type(agg, row["id"], edited, author=AUTHOR)
    applied = await record_types.edit_type(
        agg, row["id"], edited, author=AUTHOR, confirm_breaking=True
    )
    assert applied["version"] == 2


async def test_edit_type_in_enforce_mode_refuses_a_breaking_change_while_records_would_violate(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="enforce"))
    await _add_company(agg, row, {"name": "Acme"})
    edited = replace(
        _company(mode="enforce"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT, required=True)),
    )
    with pytest.raises(ConflictError, match="report"):
        await record_types.edit_type(agg, row["id"], edited, author=AUTHOR, confirm_breaking=True)
    switched = replace(edited, mode="report")
    applied = await record_types.edit_type(
        agg, row["id"], switched, author=AUTHOR, confirm_breaking=True
    )
    assert applied["mode"] == "report"


async def test_a_breaking_change_with_no_affected_records_needs_no_confirmation(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="enforce"))
    edited = replace(
        _company(mode="enforce"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT, required=True)),
    )
    assert (await record_types.edit_type(agg, row["id"], edited, author=AUTHOR))["version"] == 2


async def test_additive_edit_applies_without_confirmation(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="enforce"))
    await _add_company(agg, row, {"name": "Acme"})
    edited = replace(
        _company(mode="enforce"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT)),
    )
    applied = await record_types.edit_type(agg, row["id"], edited, author=AUTHOR)
    assert applied["version"] == 2


async def test_edit_type_refuses_a_rename_and_an_unknown_type(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company())
    with pytest.raises(RecordValidationError) as raised:
        await record_types.edit_type(agg, row["id"], _company(name="Firm"), author=AUTHOR)
    assert raised.value.errors[0]["rule"] == "immutable_name"
    with pytest.raises(NotFoundError):
        await record_types.edit_type(agg, "nope", _company(), author=AUTHOR)


async def test_archive_type_hides_it_from_describe(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company())
    await record_types.archive_type(agg, row["id"])
    assert (await record_types.describe_types(agg, project))["types"] == []
    with pytest.raises(NotFoundError):
        await record_types.require_type(agg, project, "Company")


async def test_restore_type_brings_it_and_its_records_back(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company())
    await _add_company(agg, row, {"name": "Acme"})
    await record_types.archive_type(agg, row["id"])
    restored = await record_types.restore_type(agg, row["id"])
    assert not restored["archived"]
    handle = await record_types.require_type(agg, project, "Company")
    assert handle.row["id"] == row["id"]
    restored = await record_types.restore_type(agg, row["id"])
    assert restored == await agg.cache.records.get_record_type(row["id"])


async def test_restore_is_refused_while_another_type_has_its_name(agg: AggregatorService) -> None:
    project = await _project(agg)
    old = await _define(agg, project, _company())
    await record_types.archive_type(agg, old["id"])
    await _define(agg, project, _company(name="company"))
    with pytest.raises(ConflictError, match="another type is named Company"):
        await record_types.restore_type(agg, old["id"])
    assert (await agg.cache.records.get_record_type(old["id"]))["archived"]


async def test_restore_is_refused_when_the_project_is_full(agg: AggregatorService) -> None:
    project = await _project(agg)
    old = await _define(agg, project, _company())
    await record_types.archive_type(agg, old["id"])
    field = (FieldDef("a", FieldKind.TEXT),)
    for index in range(limits.MAX_RECORD_TYPES_PER_PROJECT):
        await _define(agg, project, RecordTypeDef(name=f"T{index}", purpose="", fields=field))
    with pytest.raises(ConflictError, match=str(limits.MAX_RECORD_TYPES_PER_PROJECT)):
        await record_types.restore_type(agg, old["id"])


async def test_restoring_an_unknown_type_is_not_found(agg: AggregatorService) -> None:
    with pytest.raises(NotFoundError):
        await record_types.restore_type(agg, "nope")


async def test_require_type_caches_the_model_per_version(agg: AggregatorService) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company())
    first = await record_types.require_type(agg, project, "Company")
    again = await record_types.require_type(agg, project, "company")
    assert first.model is again.model and first.definition == _company()
    edited = replace(_company(), fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT)))
    await record_types.edit_type(agg, row["id"], edited, author=AUTHOR)
    after = await record_types.require_type(agg, project, "Company")
    assert after.model is not first.model and after.row["version"] == 2


def _base() -> RecordTypeDef:
    return RecordTypeDef(
        name="T",
        purpose="",
        fields=(
            FieldDef("a", FieldKind.TEXT, required=True, max_length=10),
            FieldDef("b", FieldKind.ENUM, options=("x", "y")),
            FieldDef("n", FieldKind.NUMBER, minimum=0),
        ),
        key_fields=("a",),
    )


def _with(base: RecordTypeDef, *fields: FieldDef, **changes: Any) -> RecordTypeDef:
    return replace(base, fields=fields, **changes)


@pytest.mark.parametrize(
    ("new_fields", "extra"),
    [
        (
            (
                FieldDef("a", FieldKind.TEXT, required=True, max_length=10),
                FieldDef("b", FieldKind.ENUM, options=("x", "y")),
                FieldDef("n", FieldKind.NUMBER, minimum=0),
                FieldDef("c", FieldKind.TEXT, required=True),
            ),
            "required",
        ),
        (
            (
                FieldDef("a", FieldKind.TEXT, required=True, max_length=10),
                FieldDef("b", FieldKind.ENUM, options=("x",)),
                FieldDef("n", FieldKind.NUMBER, minimum=0),
            ),
            "narrowed",
        ),
        (
            (
                FieldDef("a", FieldKind.TEXT, required=True, max_length=5),
                FieldDef("b", FieldKind.ENUM, options=("x", "y")),
                FieldDef("n", FieldKind.NUMBER, minimum=0),
            ),
            "tightened",
        ),
        (
            (
                FieldDef("a", FieldKind.TEXT, required=True, max_length=10),
                FieldDef("b", FieldKind.ENUM, options=("x", "y")),
                FieldDef("n", FieldKind.TEXT),
            ),
            "kind",
        ),
    ],
    ids=["new required field", "narrowed enum", "tightened constraint", "kind"],
)
def test_breaking_changes_lists_each_kind(new_fields: tuple[FieldDef, ...], extra: str) -> None:
    base = _base()
    changes = record_types.breaking_changes(base, _with(base, *new_fields, key_fields=("a",)))
    assert len(changes) >= 1 and all(isinstance(c, str) for c in changes)


def test_breaking_changes_flags_a_changed_key_and_ignores_additive_edits() -> None:
    base = _base()
    assert record_types.breaking_changes(base, replace(base, key_fields=())) != []
    wider = _with(
        base,
        FieldDef("a", FieldKind.TEXT, required=True, max_length=20),
        FieldDef("b", FieldKind.ENUM, options=("x", "y", "z")),
        FieldDef("n", FieldKind.NUMBER),
        FieldDef("extra", FieldKind.TEXT),
        key_fields=("a",),
    )
    assert record_types.breaking_changes(base, wider) == []
    # A removed field's values are hidden or deleted, so removing one breaks no record.
    assert record_types.breaking_changes(base, replace(base, fields=base.fields[:2])) == []


async def test_two_concurrent_edits_each_compare_against_the_version_before_them(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    row = (await _define_jobs(agg, project))["Company"]
    base = job_types()["Company"]
    with_x = replace(base, fields=(*base.fields, FieldDef("x", FieldKind.TEXT)))
    with_y = replace(base, fields=(*base.fields, FieldDef("y", FieldKind.TEXT)))
    await asyncio.gather(
        record_types.edit_type(agg, row["id"], with_x, author=AUTHOR),
        record_types.edit_type(agg, row["id"], with_y, author=AUTHOR),
    )
    listed = await agg.cache.records.list_type_versions(row["id"])
    versions = {v["version"]: v["summary"] for v in listed}
    first_added = "x" if "Added field x" in versions[2] else "y"
    assert f"Removed field {first_added}" in versions[3]


async def test_two_concurrent_defines_never_pass_the_type_limit(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(agg)
    monkeypatch.setattr(limits, "MAX_RECORD_TYPES_PER_PROJECT", 1)
    plain = RecordTypeDef(name="A", purpose="p", fields=(FieldDef("t", FieldKind.TEXT),))
    results = await asyncio.gather(
        _define(agg, project, plain),
        _define(agg, project, replace(plain, name="B")),
        return_exceptions=True,
    )
    assert sum(isinstance(r, ConflictError) for r in results) == 1
    assert len(await agg.cache.records.list_record_types(project)) == 1


async def test_an_edit_checks_records_outside_the_write_block_and_checks_one_written_meanwhile(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="report"))
    await _add_company(agg, row, {"name": "Acme"})
    edited = replace(
        _company(mode="report"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT, required=True)),
    )
    real = agg.cache.records.page_type_records
    reads = 0

    async def reading(type_id: str, **kw: Any) -> list[dict[str, Any]]:
        nonlocal reads
        reads += 1
        if reads == 1:
            # Another writer gets in while the records are read and checked.
            await asyncio.wait_for(_add_company(agg, row, {"name": "Globex"}), timeout=2)
        return await real(type_id, **kw)

    monkeypatch.setattr(agg.cache.records, "page_type_records", reading)
    applied = await record_types.edit_type(
        agg, row["id"], edited, author=AUTHOR, confirm_breaking=True
    )
    # The first answer was stale, so the edit was worked out again and checked both records.
    assert reads == 2 and applied["version"] == 2
    assert await agg.cache.records.count_violations(project) == {row["id"]: 2}


async def test_type_versions_page_in_sql_newest_first(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.services import record_history

    project = await _project(agg)
    row = await _define(agg, project, _company(mode="report"))
    for n in range(4):
        await record_types.edit_type(
            agg, row["id"], _company(mode="report", purpose=f"p{n}"), author=AUTHOR
        )
    real = type(agg.cache.records).list_type_versions
    asked: list[int | None] = []

    async def bounded(self: Any, type_id: str, **kwargs: Any) -> list[dict[str, Any]]:
        asked.append(kwargs.get("limit"))
        return list(await real(self, type_id, **kwargs))

    monkeypatch.setattr(type(agg.cache.records), "list_type_versions", bounded)
    seen: list[int] = []
    cursor = None
    while True:
        page = await record_history.list_versions(agg, project, "Company", limit=2, cursor=cursor)
        assert page.total == 5 and len(page.window) <= 2
        seen += [int(v["version"]) for v in page.window]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert seen == [5, 4, 3, 2, 1]
    # Each page reads its own rows plus one, never every version.
    assert asked == [3, 3, 3]


_ON_RECORDS = re.compile(r"\b(FROM|JOIN)\s+records\b")
# A query that loads record rows (their data), as opposed to counting them.
_LOADS_BODIES = re.compile(r"^SELECT\s+(\*|\w+\.\*|.*\bdata\b)")


def _record_reads(agg: AggregatorService, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every query on the records table from now on, through FROM or JOIN."""
    db = agg.cache._db
    seen: list[str] = []
    real = db.query

    def watch(sql: str, *args: Any, **kwargs: Any) -> Any:
        if _ON_RECORDS.search(sql):
            seen.append(" ".join(sql.split()))
        return real(sql, *args, **kwargs)

    monkeypatch.setattr(db, "query", watch)
    return seen


async def test_an_edit_reads_the_types_records_by_keyset_without_counting(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pages of OFFSET, each with its own COUNT(*), made an edit quadratic in the type's size
    (S1-01); every record is still checked, across pages."""
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="report"))
    for n in range(1001):  # three pages
        await _add_company(agg, row, {"name": f"Co {n}"})
    edited = replace(
        _company(mode="report"),
        fields=(*_company().fields, FieldDef("tier", FieldKind.TEXT, required=True)),
    )
    reads = _record_reads(agg, monkeypatch)
    with pytest.raises(ConflictError, match="1001 record"):
        await record_types.edit_type(agg, row["id"], edited, author=AUTHOR)
    # The loads page by keyset; the edit stamp beside them only counts (guarding a concurrent edit).
    loads = [q for q in reads if _LOADS_BODIES.search(q)]
    assert loads and not [q for q in loads if "COUNT(" in q or "OFFSET" in q]


async def test_an_edit_that_cannot_change_validity_loads_no_record_bodies(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(agg)
    row = await _define(agg, project, _company(mode="report"))
    await _add_company(agg, row, {"name": "Acme"})
    reads = _record_reads(agg, monkeypatch)
    applied = await record_types.edit_type(
        agg, row["id"], _company(mode="report", purpose="Companies we work with"), author=AUTHOR
    )
    assert applied["version"] == 2
    # Only the edit stamp (a count and the latest change, guarding a concurrent edit) touches
    # the records; none of them is loaded.
    assert reads and not [q for q in reads if _LOADS_BODIES.search(q)]
