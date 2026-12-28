"""A record's History: who changed which field from what to what, and when."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import NotFoundError
from notesmcp.core.fence import Fence
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import record_changes, record_history, record_types, records
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")
PERSON = Actor(prefix="nmk_phone", label="Phone", scope="write", kind="person")


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _person_type() -> RecordTypeDef:
    return RecordTypeDef(
        name="Employee",
        purpose="",
        fields=(
            FieldDef("name", FieldKind.TEXT),
            FieldDef("status", FieldKind.TEXT),
            FieldDef("salary", FieldKind.NUMBER),
        ),
    )


async def _setup(agg: AggregatorService) -> tuple[str, dict[str, Any]]:
    project = str((await agg.create_project("People")).id)
    await record_types.define_type(agg, project, _person_type(), author="tester")
    with acting_as(PERSON):
        made = await records.write_record(
            agg, project, "Employee", {"name": "Ada", "status": "Hired"}, author="Phone"
        )
    return project, made.record


async def test_each_write_logs_who_changed_which_field_from_what_to_what(
    agg: AggregatorService,
) -> None:
    project, rec = await _setup(agg)
    with acting_as(AGENT):
        await records.write_record(
            agg,
            project,
            "Employee",
            {"status": "Promoted", "salary": 120},
            record_id=rec["id"],
            author="claude-desktop",
        )
        # The same values again change nothing and log nothing.
        await records.write_record(
            agg, project, "Employee", {"status": "Promoted"}, record_id=rec["id"], author="x"
        )
    page = await record_changes.list_record_changes(agg, rec["id"])
    assert [(c["op"], c["actor"], c["actor_kind"]) for c in page.items] == [
        ("update", "claude-desktop", "agent"),
        ("create", "Phone", "person"),
    ]
    assert page.items[0]["diff"] == {"status": ["Hired", "Promoted"], "salary": [None, 120]}
    assert page.items[1]["diff"] == {"name": [None, "Ada"], "status": [None, "Hired"]}
    assert page.items[0]["at"] >= page.items[1]["at"]


async def test_archive_and_restore_are_logged(agg: AggregatorService) -> None:
    _, rec = await _setup(agg)
    await records.archive_record(agg, rec["id"], True)
    await records.archive_record(agg, rec["id"], True)  # already archived: nothing new
    await records.archive_record(agg, rec["id"], False)
    page = await record_changes.list_record_changes(agg, rec["id"])
    assert [c["op"] for c in page.items] == ["restore", "archive", "create"]
    assert page.items[0]["actor_kind"] == "person" and page.items[0]["diff"] is None


async def test_history_pages_by_cursor_and_goes_with_the_record(
    agg: AggregatorService,
) -> None:
    project, rec = await _setup(agg)
    for n in range(4):
        await records.write_record(
            agg, project, "Employee", {"salary": n}, record_id=rec["id"], author="web"
        )
    first = await record_changes.list_record_changes(agg, rec["id"], limit=3)
    assert len(first.items) == 3 and first.next_cursor
    rest = await record_changes.list_record_changes(
        agg, rec["id"], limit=3, cursor=first.next_cursor
    )
    assert [c["diff"] for c in rest.items][-1] == {"name": [None, "Ada"], "status": [None, "Hired"]}
    assert len(first.items) + len(rest.items) == 5 and rest.next_cursor is None
    await records.delete_record(agg, rec["id"])
    with pytest.raises(NotFoundError):
        await record_changes.list_record_changes(agg, rec["id"])
    assert await agg.cache.records.list_record_changes(rec["id"], limit=10) == []


async def test_a_fenced_caller_cannot_read_history_outside_its_projects(
    agg: AggregatorService,
) -> None:
    _, rec = await _setup(agg)
    fence = Fence(roots=(("elsewhere", "read"),), read=frozenset({"elsewhere"}), write=frozenset())
    fenced = Actor(prefix="nmk_f", label="f", scope="read", fence=fence)
    with acting_as(fenced), pytest.raises(NotFoundError):
        await record_changes.list_record_changes(agg, rec["id"])


def _without_salary() -> RecordTypeDef:
    fields = tuple(f for f in _person_type().fields if f.name != "salary")
    return replace(_person_type(), fields=fields)


async def _paid(agg: AggregatorService) -> tuple[str, str]:
    """A record whose salary was set and changed, and its type."""
    project, rec = await _setup(agg)
    for salary in (120, 130):
        await records.write_record(
            agg, project, "Employee", {"salary": salary}, record_id=rec["id"], author="web"
        )
    row = await agg.cache.records.get_record(rec["id"])
    assert row is not None
    return str(rec["id"]), str(row["type_id"])


async def test_deleting_a_fields_values_for_good_takes_them_out_of_history(
    agg: AggregatorService,
) -> None:
    rid, type_id = await _paid(agg)
    await record_types.edit_type(agg, type_id, _without_salary(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    page = await record_changes.list_record_changes(agg, rid)
    assert "salary" not in str(page.items) and "120" not in str([c["diff"] for c in page.items])
    assert [c["op"] for c in page.items] == ["update", "update", "create"]
    assert page.items[-1]["diff"] == {"name": [None, "Ada"], "status": [None, "Hired"]}


async def test_hiding_a_fields_values_keeps_its_history(agg: AggregatorService) -> None:
    rid, type_id = await _paid(agg)
    await record_types.edit_type(agg, type_id, _without_salary(), author="t",
                                 confirm_breaking=True, removed_values="keep")  # fmt: skip
    page = await record_changes.list_record_changes(agg, rid)
    assert page.items[0]["diff"] == {"salary": [120, 130]}


async def test_history_follows_a_renamed_field_so_deleting_it_later_finds_the_old_values(
    agg: AggregatorService,
) -> None:
    rid, type_id = await _paid(agg)
    old = _person_type()
    renamed = replace(old, fields=tuple(
        replace(f, name="pay") if f.name == "salary" else f for f in old.fields))  # fmt: skip
    await record_types.edit_type(agg, type_id, renamed, author="t", confirm_breaking=True,
                                 renames={"salary": "pay"})  # fmt: skip
    page = await record_changes.list_record_changes(agg, rid)
    assert page.items[0]["diff"] == {"pay": [120, 130]}
    await record_types.edit_type(agg, type_id, _without_salary(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    left = await record_changes.list_record_changes(agg, rid)
    assert "pay" not in str([c["diff"] for c in left.items])


async def test_editing_one_type_leaves_another_types_history(agg: AggregatorService) -> None:
    rid, _ = await _paid(agg)
    project = str((await agg.create_project("Other")).id)
    await record_types.define_type(agg, project, _person_type(), author="t")
    made = await records.write_record(
        agg, project, "Employee", {"name": "Bo", "status": "New", "salary": 7}, author="t"
    )
    row = await agg.cache.records.get_record(made.record["id"])
    assert row is not None
    await record_types.edit_type(agg, str(row["type_id"]), _without_salary(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    page = await record_changes.list_record_changes(agg, rid)
    assert page.items[0]["diff"] == {"salary": [120, 130]}


async def test_deleting_values_for_good_drops_the_types_rejected_writes(
    agg: AggregatorService,
) -> None:
    _, type_id = await _paid(agg)
    row = await agg.cache.records.get_record_type(type_id)
    assert row is not None
    bad = {"name": "Bo", "status": "New", "salary": "a secret"}
    await record_history.log_failure(agg, row["project_id"], row["name"], bad, record_id=None,
                                     upsert=False, errors=[], author="t")  # fmt: skip
    await record_types.edit_type(agg, type_id, _without_salary(), author="t",
                                 confirm_breaking=True, removed_values="delete")  # fmt: skip
    async with agg.cache._db.query("SELECT COUNT(*) FROM record_failures") as cur:
        left = await cur.fetchone()
    assert left is not None and int(left[0]) == 0
