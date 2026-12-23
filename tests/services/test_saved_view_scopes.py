"""Saved views belong to a page: the Tasks page, or one record type's table."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, NotFoundError, ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_types, saved_views
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
LEAD = RecordTypeDef(
    name="Lead",
    purpose="leads",
    fields=(
        FieldDef("name", FieldKind.TEXT, required=True),
        FieldDef("notes", FieldKind.TEXT, long=True),
        FieldDef("amount", FieldKind.NUMBER),
        FieldDef("stage", FieldKind.ENUM, options=("new", "won")),
    ),
)
WON = {
    "sort": "amount:desc",
    "filters": [{"field": "stage", "op": "eq", "value": "won"}],
    "cols": ["name", "amount"],
    "q": "acme",
}


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _lead_scope(agg: AggregatorService) -> tuple[str, str]:
    project = str((await agg.create_project("Sales")).id)
    made = await record_types.define_type(agg, project, LEAD, author=AUTHOR)
    return project, f"record_type:{made['id']}"


async def test_a_view_is_listed_only_on_its_own_page(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    await saved_views.create_view(agg, "tasks", "Mine", {"tab": "all", "mine": True})
    await saved_views.create_view(agg, lead, "Won deals", WON)
    tasks = await saved_views.list_views(agg, "tasks")
    records = await saved_views.list_views(agg, lead)
    assert [v["name"] for v in tasks] == ["Mine"]
    assert [(v["name"], v["scope"], v["state"], v["dropped"]) for v in records] == [
        ("Won deals", lead, WON, [])
    ]


async def test_the_same_name_can_live_on_two_pages_but_not_twice_on_one(
    agg: AggregatorService,
) -> None:
    _, lead = await _lead_scope(agg)
    await saved_views.create_view(agg, "tasks", "Weekly", {})
    await saved_views.create_view(agg, lead, "Weekly", {})
    with pytest.raises(ConflictError):
        await saved_views.create_view(agg, lead, "weekly", {})


@pytest.mark.parametrize(
    ("scope", "state", "field"),
    [
        ("tasks", {"tab": "all", "colour": "red"}, "state.colour"),
        ("record", {"sort": "amount:desc", "group": "x"}, "state.group"),
        ("record", {"sort": "notes:asc"}, "state.sort"),
        ("record", {"sort": "amount:sideways"}, "state.sort"),
        ("record", {"filters": [{"field": "gone", "op": "eq", "value": "x"}]}, "state.filters[0]"),
        ("record", {"filters": [{"field": "name", "op": "lt", "value": "x"}]}, "state.filters[0]"),
        ("record", {"filters": [{"field": "name", "op": "eq", "value": 3}]}, "state.filters[0]"),
        ("record", {"filters": [{"field": "name", "op": "eq"}]}, "state.filters[0]"),
        ("record", {"cols": ["name", "gone"]}, "state.cols"),
        ("record", {"cols": []}, "state.cols"),
        ("record", {"q": 5}, "state.q"),
        ("record", {"layout": "kanban"}, "state.layout"),
        ("record", {"group": "name"}, "state.group"),
        ("tasks", {"layout": "kanban"}, "layout"),
    ],
)
async def test_a_state_the_page_cannot_show_is_refused(
    agg: AggregatorService, scope: str, state: dict[str, Any], field: str
) -> None:
    _, lead = await _lead_scope(agg)
    with pytest.raises(ValidationError) as caught:
        await saved_views.create_view(agg, lead if scope == "record" else scope, "V", state)
    assert caught.value.field == field


async def test_a_board_keeps_its_layout_and_the_enum_it_groups_by(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    board = {"layout": "board", "group": "stage", "q": "acme"}
    await saved_views.create_view(agg, lead, "Pipeline", board)
    await saved_views.create_view(agg, "tasks", "Doing", {"group": "status", "layout": "board"})
    (view,) = await saved_views.list_views(agg, lead)
    (tasks,) = await saved_views.list_views(agg, "tasks")
    assert (view["state"], view["dropped"]) == (board, [])
    assert tasks["state"] == {"group": "status", "layout": "board"}


async def test_more_than_ten_filters_are_refused(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    many = [{"field": "name", "op": "contains", "value": str(i)} for i in range(11)]
    with pytest.raises(ValidationError) as caught:
        await saved_views.create_view(agg, lead, "V", {"filters": many})
    assert caught.value.field == "state.filters"


@pytest.mark.parametrize("scope", ["", "projects", "record_type:", "record_type:nope"])
async def test_an_unknown_page_is_refused(agg: AggregatorService, scope: str) -> None:
    with pytest.raises((ValidationError, NotFoundError)):
        await saved_views.list_views(agg, scope)
    with pytest.raises((ValidationError, NotFoundError)):
        await saved_views.create_view(agg, scope, "V", {})


async def test_the_cap_counts_each_page_alone(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    for i in range(saved_views.MAX_VIEWS):
        await saved_views.create_view(agg, "tasks", f"T{i}", {})
    with pytest.raises(ValidationError):
        await saved_views.create_view(agg, "tasks", "one more", {})
    await saved_views.create_view(agg, lead, "still fine", {})


async def test_a_view_reports_what_the_type_no_longer_has(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    await saved_views.create_view(
        agg,
        lead,
        "Old",
        {
            "sort": "stage:asc",
            "filters": [
                {"field": "name", "op": "contains", "value": "a"},
                {"field": "stage", "op": "eq", "value": "won"},
            ],
            "cols": ["name", "stage"],
            "layout": "board",
            "group": "stage",
        },
    )
    type_id = lead.split(":", 1)[1]
    without_stage = replace(LEAD, fields=LEAD.fields[:3])
    await record_types.edit_type(agg, type_id, without_stage, author=AUTHOR)
    (view,) = await saved_views.list_views(agg, lead)
    assert view["state"] == {
        "filters": [{"field": "name", "op": "contains", "value": "a"}],
        "cols": ["name"],
        "layout": "board",
    }
    assert view["dropped"] == ["sort", "filters[1]", "cols.stage", "group"]


async def test_an_archived_type_has_no_views_to_show(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    await saved_views.create_view(agg, lead, "Won deals", WON)
    await record_types.archive_type(agg, lead.split(":", 1)[1])
    with pytest.raises(NotFoundError):
        await saved_views.list_views(agg, lead)


async def test_the_export_keeps_every_page_and_its_scope(agg: AggregatorService) -> None:
    _, lead = await _lead_scope(agg)
    await saved_views.create_view(agg, "tasks", "Mine", {"mine": True})
    await saved_views.create_view(agg, lead, "Won deals", WON)
    exported = await agg.cache.list_saved_views()
    assert sorted((v["scope"], v["name"]) for v in exported) == [
        (lead, "Won deals"),
        ("tasks", "Mine"),
    ]


@pytest.mark.parametrize(
    ("page", "state"),
    [
        ("tasks", {"tab": []}),
        ("tasks", {"group": {}}),
        ("tasks", {"layout": ["board"]}),
        ("lead", {"layout": []}),
        ("lead", {"cols": [["name"]]}),
    ],
)
async def test_a_list_or_object_where_a_choice_belongs_is_refused(
    agg: AggregatorService, page: str, state: dict[str, Any]
) -> None:
    """A 422 naming the field, never a crash on an unhashable value."""
    scope = (await _lead_scope(agg))[1] if page == "lead" else "tasks"
    with pytest.raises(ValidationError):
        await saved_views.create_view(agg, scope, "Odd", state)
