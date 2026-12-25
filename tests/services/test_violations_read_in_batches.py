"""A page of violations reads its records' references once, not once per row (S1-04)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_history, record_types, records
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
COMPANY = RecordTypeDef(
    name="Company",
    purpose="companies",
    fields=(FieldDef("name", FieldKind.TEXT, required=True),),
    summary_fields=("name",),
    key_fields=("name",),
    mode="report",
)
CONTACT = RecordTypeDef(
    name="Contact",
    purpose="people",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("company", FieldKind.REFERENCE, target_type="Company"),
    ),
    summary_fields=("name", "company"),
    mode="report",
)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def test_violation_summaries_prefetch_their_references(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = str((await agg.create_project("Sales")).id)
    await record_types.define_type(agg, project, COMPANY, author=AUTHOR)
    contact = await record_types.define_type(agg, project, CONTACT, author=AUTHOR)
    for n in range(3):
        company = await records.write_record(
            agg, project, "Company", {"name": f"Co {n}"}, author=AUTHOR
        )
        await records.write_record(
            agg,
            project,
            "Contact",
            {"name": f"P {n}", "company": company.record["id"]},
            author=AUTHOR,
        )
    stricter = replace(
        CONTACT, fields=(*CONTACT.fields, FieldDef("phone", FieldKind.TEXT, required=True))
    )
    await record_types.edit_type(agg, contact["id"], stricter, author=AUTHOR, confirm_breaking=True)
    reads = 0
    real = agg.cache.records.get_records_by_ids

    async def counting(ids: Any) -> Any:
        nonlocal reads
        reads += 1
        return await real(ids)

    monkeypatch.setattr(agg.cache.records, "get_records_by_ids", counting)
    page = await record_history.list_violations(agg, project, "Contact")
    assert len(page["items"]) == 3
    assert reads <= 2  # the violating records, then every company they show


async def test_the_prefetch_reads_only_the_references_a_row_shows(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A compact row previews the first PREVIEW_ITEMS of a reference list (and counts them all);
    the prefetch read every id of the list (CodeRabbit on #241)."""
    from notesmcp.services.record_reader import PREVIEW_ITEMS, RecordReader

    team = RecordTypeDef(
        name="Team",
        purpose="teams",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True),
            FieldDef(
                "members",
                FieldKind.LIST,
                item=FieldDef("member", FieldKind.REFERENCE, target_type="Contact"),
            ),
        ),
        summary_fields=("name", "members"),
        mode="report",
    )
    asked: list[int] = []

    async def counting(ids: Any) -> list[Any]:
        asked.append(len(ids))
        return []

    monkeypatch.setattr(agg.cache.records, "get_records_by_ids", counting)
    reader = RecordReader(agg, {"t": team}, {"t": "Team"})
    stored = [{"id": "r1", "data": {"name": "A", "members": [f"c{n}" for n in range(50)]}}]
    await reader.prefetch_references(team, stored, ["name", "members"])
    assert asked == [PREVIEW_ITEMS]


async def test_an_included_reference_list_is_prefetched_as_far_as_it_is_expanded(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """include expands up to RELATED_SHOWN targets but the prefetch read only the preview's
    PREVIEW_ITEMS, so the rest were read one query each (code review of #241)."""
    from notesmcp.services.record_reader import RELATED_SHOWN, RecordReader

    team = RecordTypeDef(
        name="Team",
        purpose="teams",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True),
            FieldDef(
                "members",
                FieldKind.LIST,
                item=FieldDef("member", FieldKind.REFERENCE, target_type="Contact"),
            ),
        ),
        summary_fields=("name", "members"),
        mode="report",
    )
    asked: list[int] = []

    async def counting(ids: Any) -> list[Any]:
        asked.append(len(ids))
        return []

    monkeypatch.setattr(agg.cache.records, "get_records_by_ids", counting)
    reader = RecordReader(agg, {"t": team}, {"t": "Team"})
    stored = [{"id": "r1", "data": {"name": "A", "members": [f"c{n}" for n in range(50)]}}]
    await reader.prefetch_references(team, stored, ["name", "members"], expanded=["members"])
    assert asked == [RELATED_SHOWN]
    stored_record = {"id": "r1", "type_id": "t", "data": stored[0]["data"]}
    await reader.related(team, stored_record, ["members"])
    assert asked == [RELATED_SHOWN], "related() read a target the prefetch left out"
