"""Renaming and removing a type's fields never loses or locks the values already stored."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import (
    ConfirmRequiredError,
    ConflictError,
    RecordValidationError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_history, record_reads, record_types, records
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
TITLE = FieldDef("title", FieldKind.TEXT, required=True)
OWNER = FieldDef("owner", FieldKind.TEXT)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _deal(*fields: FieldDef, **changes: Any) -> RecordTypeDef:
    return RecordTypeDef(name="Deal", purpose="", fields=fields, **changes)


async def _setup(
    agg: AggregatorService, type_def: RecordTypeDef, *values: dict[str, Any]
) -> tuple[str, str, list[str]]:
    project = str((await agg.create_project("Sales")).id)
    row = await record_types.define_type(agg, project, type_def, author=AUTHOR)
    made = [await _write(agg, project, v) for v in values]
    return project, str(row["id"]), [str(m.record["id"]) for m in made]


async def _write(
    agg: AggregatorService, project: str, values: dict[str, Any], record_id: str | None = None
) -> records.WriteResult:
    return await records.write_record(
        agg, project, "Deal", values, record_id=record_id, author=AUTHOR
    )


async def _data(agg: AggregatorService, record_id: str) -> dict[str, Any]:
    stored = await agg.cache.records.get_record(record_id)
    assert stored is not None
    return dict(stored["data"])


@pytest.mark.parametrize("mode", ["report", "enforce"])
async def test_a_renamed_field_keeps_every_value(agg: AggregatorService, mode: str) -> None:
    old = _deal(TITLE, OWNER, mode=mode)
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    new = replace(old, fields=(TITLE, replace(OWNER, name="account_owner")))
    await record_types.edit_type(
        agg, type_id, new, author=AUTHOR, renames={"owner": "account_owner"}
    )
    assert await _data(agg, rid) == {"title": "A", "account_owner": "Ann"}
    saved = await _write(agg, project, {"title": "B"}, rid)
    assert saved.violations == ()
    versions = await agg.cache.records.list_type_versions(type_id)
    assert "Renamed field owner to account_owner" in {v["summary"] for v in versions}


async def test_two_fields_can_swap_names(agg: AggregatorService) -> None:
    old = _deal(TITLE, OWNER)
    _, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    new = replace(old, fields=(replace(TITLE, name="owner"), replace(OWNER, name="title")))
    await record_types.edit_type(
        agg, type_id, new, author=AUTHOR, renames={"owner": "title", "title": "owner"}
    )
    assert await _data(agg, rid) == {"title": "Ann", "owner": "A"}


async def test_a_renamed_key_field_still_finds_its_record(agg: AggregatorService) -> None:
    old = _deal(TITLE, OWNER, key_fields=("title",))
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A"})
    new = _deal(replace(TITLE, name="name"), OWNER, key_fields=("name",))
    await record_types.edit_type(agg, type_id, new, author=AUTHOR, renames={"title": "name"})
    found = await records.write_record(
        agg, project, "Deal", {"name": "A", "owner": "Bo"}, upsert=True, author=AUTHOR
    )
    assert (found.created, str(found.record["id"])) == (False, rid)


async def test_a_renamed_reference_field_keeps_its_back_links(agg: AggregatorService) -> None:
    parent = FieldDef("parent", FieldKind.REFERENCE, target_type="Deal")
    old = _deal(TITLE, parent)
    project, type_id, (first,) = await _setup(agg, old, {"title": "A"})
    await _write(agg, project, {"title": "B", "parent": first})
    new = replace(old, fields=(TITLE, replace(parent, name="part_of")))
    await record_types.edit_type(agg, type_id, new, author=AUTHOR, renames={"parent": "part_of"})
    rows, _ = await agg.cache.records.list_referrers(first, limit=5)
    assert [r["field"] for r in rows] == ["part_of"]


@pytest.mark.parametrize(
    "renames",
    [{"nope": "owner"}, {"owner": "nope"}, {"owner": "title"}],
    ids=["unknown old name", "unknown new name", "onto a field that stays"],
)
async def test_a_rename_that_cannot_be_right_is_refused(
    agg: AggregatorService, renames: dict[str, str]
) -> None:
    old = _deal(TITLE, OWNER)
    _, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    with pytest.raises(ValidationError, match="renames"):
        await record_types.edit_type(agg, type_id, old, author=AUTHOR, renames=renames)
    assert await _data(agg, rid) == {"title": "A", "owner": "Ann"}


@pytest.mark.parametrize("mode", ["report", "enforce"])
async def test_removing_a_field_with_values_asks_and_names_the_count(
    agg: AggregatorService, mode: str
) -> None:
    old = _deal(TITLE, OWNER, mode=mode)
    _, type_id, _ = await _setup(
        agg, old, {"title": "A", "owner": "Ann"}, {"title": "B", "owner": "Bo"}, {"title": "C"}
    )
    with pytest.raises(ConfirmRequiredError) as asked:
        await record_types.edit_type(
            agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR, confirm_breaking=True
        )
    details = asked.value.details()
    assert (details["affected"], details["removed"]) == (0, [{"field": "owner", "records": 2}])


async def test_removing_an_empty_field_asks_nothing(agg: AggregatorService) -> None:
    old = _deal(TITLE, OWNER)
    _, type_id, _ = await _setup(agg, old, {"title": "A"})
    edited = await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR
    )
    assert edited["version"] == 2


@pytest.mark.parametrize("mode", ["report", "enforce"])
async def test_kept_values_are_hidden_block_nothing_and_come_back(
    agg: AggregatorService, mode: str
) -> None:
    old = _deal(TITLE, OWNER, mode=mode)
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    slim = replace(old, fields=(TITLE,))
    await record_types.edit_type(agg, type_id, slim, author=AUTHOR, removed_values="keep")
    assert (await record_history.list_violations(agg, project, "Deal"))["total"] == 0
    saved = await _write(agg, project, {"title": "B"}, rid)
    assert saved.violations == ()
    assert "owner" not in record_reads.record_view(saved.record, slim)
    await record_types.edit_type(agg, type_id, old, author=AUTHOR)
    assert await _data(agg, rid) == {"title": "B", "owner": "Ann"}


async def test_deleted_values_are_gone(agg: AggregatorService) -> None:
    old = _deal(TITLE, OWNER)
    _, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR, removed_values="delete"
    )
    assert await _data(agg, rid) == {"title": "A"}


async def test_deleting_one_fields_values_leaves_earlier_hidden_ones(
    agg: AggregatorService,
) -> None:
    note = FieldDef("note", FieldKind.TEXT)
    old = _deal(TITLE, OWNER, note)
    _, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann", "note": "n"})
    await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE, note)), author=AUTHOR, removed_values="keep"
    )
    await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR, removed_values="delete"
    )
    assert await _data(agg, rid) == {"title": "A", "owner": "Ann"}


async def test_a_removed_part_of_a_group_is_kept_and_blocks_nothing(
    agg: AggregatorService,
) -> None:
    low, high = FieldDef("low", FieldKind.NUMBER), FieldDef("high", FieldKind.NUMBER)
    pay = FieldDef("pay", FieldKind.OBJECT, fields=(low, high))
    old = _deal(TITLE, pay, mode="enforce")
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A", "pay": {"low": 1, "high": 2}})
    slim = replace(old, fields=(TITLE, replace(pay, fields=(low,))))
    with pytest.raises(ConfirmRequiredError) as asked:
        await record_types.edit_type(agg, type_id, slim, author=AUTHOR)
    assert asked.value.details()["removed"] == [{"field": "pay.high", "records": 1}]
    await record_types.edit_type(agg, type_id, slim, author=AUTHOR, removed_values="keep")
    await _write(agg, project, {"title": "B"}, rid)
    assert await _data(agg, rid) == {"title": "B", "pay": {"low": 1, "high": 2}}


async def test_an_unknown_field_sent_by_the_caller_is_still_refused(
    agg: AggregatorService,
) -> None:
    old = _deal(TITLE, OWNER)
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann"})
    await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR, removed_values="keep"
    )
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"owner": "Bo"}, rid)


async def test_an_edit_based_on_an_older_version_is_refused(agg: AggregatorService) -> None:
    old = _deal(TITLE, OWNER)
    _, type_id, _ = await _setup(agg, old)
    extra = replace(old, fields=(*old.fields, FieldDef("stage", FieldKind.TEXT)))
    await record_types.edit_type(agg, type_id, extra, author="agent", expected_version=1)
    with pytest.raises(StaleWriteError):
        await record_types.edit_type(agg, type_id, old, author=AUTHOR, expected_version=1)
    row = await agg.cache.records.get_record_type(type_id)
    assert row is not None and row["version"] == 2


async def test_a_rename_onto_a_removed_fields_kept_values_is_refused(
    agg: AggregatorService,
) -> None:
    note = FieldDef("note", FieldKind.TEXT)
    old = _deal(TITLE, OWNER, note)
    _, type_id, (rid,) = await _setup(agg, old, {"title": "A", "owner": "Ann", "note": "N"})
    without = replace(old, fields=(TITLE, note))
    await record_types.edit_type(agg, type_id, without, author=AUTHOR, removed_values="keep")
    onto = replace(old, fields=(TITLE, OWNER))
    with pytest.raises(ValidationError, match="1 record"):
        await record_types.edit_type(agg, type_id, onto, author=AUTHOR, renames={"note": "owner"})
    assert await _data(agg, rid) == {"title": "A", "owner": "Ann", "note": "N"}


async def test_a_field_cannot_return_while_its_kept_references_lead_nowhere(
    agg: AggregatorService,
) -> None:
    parent = FieldDef("parent", FieldKind.REFERENCE, target_type="Deal")
    old = _deal(TITLE, parent)
    project, type_id, (target, rid) = await _setup(agg, old, {"title": "B"}, {"title": "A"})
    await _write(agg, project, {"parent": target}, rid)
    await record_types.edit_type(agg, type_id, _deal(TITLE), author=AUTHOR, removed_values="keep")
    await records.delete_record(agg, target)
    with pytest.raises(ConflictError, match="parent"):
        await record_types.edit_type(agg, type_id, old, author=AUTHOR)
    await _write(agg, project, {"title": "A2"}, rid)
    assert await _data(agg, rid) == {"title": "A2", "parent": target}


async def test_a_field_cannot_return_to_a_refusing_type_with_values_it_refuses(
    agg: AggregatorService,
) -> None:
    stage = FieldDef("stage", FieldKind.ENUM, options=("won", "lost"))
    old = _deal(TITLE, stage, mode="enforce")
    project, type_id, (rid,) = await _setup(agg, old, {"title": "A", "stage": "won"})
    await record_types.edit_type(
        agg, type_id, replace(old, fields=(TITLE,)), author=AUTHOR, removed_values="keep"
    )
    narrower = replace(old, fields=(TITLE, replace(stage, options=("lost",))))
    with pytest.raises(ConflictError, match="1 record"):
        await record_types.edit_type(agg, type_id, narrower, author=AUTHOR)
    await _write(agg, project, {"title": "A2"}, rid)
    assert await _data(agg, rid) == {"title": "A2", "stage": "won"}


async def test_a_target_deleted_while_its_field_returns_refuses_the_edit(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = replace(OWNER, kind=FieldKind.REFERENCE, target_type="Person")
    project = str((await agg.create_project("Sales")).id)
    person = RecordTypeDef(name="Person", purpose="", fields=(TITLE,))
    await record_types.define_type(agg, project, person, author=AUTHOR)
    ann = await records.write_record(agg, project, "Person", {"title": "Ann"}, author=AUTHOR)
    target = str(ann.record["id"])
    old = _deal(TITLE, owner)
    type_id = str((await record_types.define_type(agg, project, old, author=AUTHOR))["id"])
    await _write(agg, project, {"title": "A", "owner": target})
    await record_types.edit_type(agg, type_id, _deal(TITLE), author=AUTHOR, removed_values="keep")
    plan_edit = record_types._plan_edit

    async def plan_then_lose_the_target(*args: Any, **kwargs: Any) -> Any:
        plan = await plan_edit(*args, **kwargs)
        await records.delete_record(agg, target)
        return plan

    monkeypatch.setattr(record_types, "_plan_edit", plan_then_lose_the_target)
    with pytest.raises(ConflictError, match="owner"):
        await record_types.edit_type(agg, type_id, old, author=AUTHOR)
    row = await agg.cache.records.get_record_type(type_id)
    assert row is not None and row["version"] == 2


@pytest.mark.parametrize("buyer", ["Bo", "Ann"], ids=["other value", "same value"])
async def test_a_rename_makes_a_form_opened_before_it_stale(
    agg: AggregatorService, buyer: str
) -> None:
    project = str((await agg.create_project("Sales")).id)
    text = replace(OWNER, kind=FieldKind.TEXT)
    old = _deal(TITLE, text, replace(text, name="buyer"))
    type_id = str((await record_types.define_type(agg, project, old, author=AUTHOR))["id"])
    held = await records.write_record(
        agg, project, "Deal", {"title": "A", "owner": "Ann", "buyer": buyer}, author=AUTHOR
    )
    bare = await records.write_record(agg, project, "Deal", {"title": "B"}, author=AUTHOR)
    swap = {"owner": "buyer", "buyer": "owner"}
    await record_types.edit_type(agg, type_id, old, author=AUTHOR, renames=swap)
    after = await agg.cache.records.get_record(str(held.record["id"]))
    same = await agg.cache.records.get_record(str(bare.record["id"]))
    assert after is not None and same is not None
    assert after["data"] == {"title": "A", "owner": buyer, "buyer": "Ann"}
    assert after["updated_at"] > held.record["updated_at"]
    assert same["updated_at"] == bare.record["updated_at"]


async def test_deleting_more_values_than_were_reviewed_asks_again(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Sales")).id)
    text = replace(OWNER, kind=FieldKind.TEXT)
    old = _deal(TITLE, text)
    type_id = str((await record_types.define_type(agg, project, old, author=AUTHOR))["id"])
    await records.write_record(agg, project, "Deal", {"title": "A", "owner": "Ann"}, author=AUTHOR)
    with pytest.raises(ConfirmRequiredError) as first:
        await record_types.edit_type(agg, type_id, _deal(TITLE), author=AUTHOR)
    await records.write_record(agg, project, "Deal", {"title": "B", "owner": "Bo"}, author=AUTHOR)

    async def delete(reviewed: str) -> None:
        await record_types.edit_type(
            agg,
            type_id,
            _deal(TITLE),
            author=AUTHOR,
            removed_values="delete",
            reviewed_removal=reviewed,
        )

    with pytest.raises(ConfirmRequiredError) as second:
        await delete(first.value.details()["reviewed_removal"])
    assert second.value.details()["removed"] == [{"field": "owner", "records": 2}]
    await delete(second.value.details()["reviewed_removal"])
    row = await agg.cache.records.get_record_type(type_id)
    assert row is not None and row["version"] == 2


async def test_a_list_leaves_out_values_kept_inside_a_group(agg: AggregatorService) -> None:
    project = str((await agg.create_project("Sales")).id)
    text = replace(OWNER, kind=FieldKind.TEXT)
    group = FieldDef("terms", FieldKind.OBJECT, fields=(text, replace(text, name="buyer")))
    type_id = str(
        (await record_types.define_type(agg, project, _deal(TITLE, group), author=AUTHOR))["id"]
    )
    await records.write_record(
        agg,
        project,
        "Deal",
        {"title": "A", "terms": {"owner": "Ann", "buyer": "Bo"}},
        author=AUTHOR,
    )
    smaller = _deal(TITLE, replace(group, fields=(text,)))
    await record_types.edit_type(agg, type_id, smaller, author=AUTHOR, removed_values="keep")
    page = await record_reads.find_records(agg, project, "Deal", fields=["terms"])
    assert page["items"][0]["terms"] == {"owner": "Ann"}
