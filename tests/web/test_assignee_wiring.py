"""The pages wire local assignees: item field, Tasks meta and filter, bulk Assign, Settings name."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.aggregator._row import row_assignee

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"


def _js(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def test_the_item_page_picks_the_assignee_from_the_project_people_with_undo() -> None:
    js = _js("item.js")
    assert 'id="assignee-btn" aria-haspopup="listbox"' in js
    assert "NM.server.projects.people(key)" in js and "queries.assignees" not in js
    assert "undoable ? function ()" in js[js.index("function assign(o)") :]


def test_tasks_rows_show_the_assignee_and_mine_includes_my_name() -> None:
    js = _js("tasks.js")
    assert "if (t.assignee) bits.push(" in js
    assert "state.mine && !isMine(t)" in js and "NM.server.settings.me()" in js
    assert "Set your name in Settings" in js


def test_bulk_and_palette_assign_through_one_action() -> None:
    assert '["assign", "Assign to…", ""]' in _js("paletteactions.js")
    tasks_html = (STATIC.parent / "templates" / "tasks.html").read_text(encoding="utf-8")
    assert 'data-pal="assign"' in tasks_html


def test_settings_sets_my_name() -> None:
    js = _js("settings.js")
    assert 'id="me-form"' in js and "NM.server.settings.setMe(" in js


@pytest.mark.parametrize(
    ("row", "name"),
    [
        ({"local_assignee": "Sam", "synced_assignee": "Ana B"}, "Sam"),
        ({"local_assignee": None, "synced_assignee": "Ana B"}, "Ana B"),
        ({"local_assignee": None, "synced_assignee": None}, None),
    ],
)
def test_an_items_assignee_is_local_text_or_the_sources_name(
    row: dict[str, str], name: str | None
) -> None:
    assert row_assignee(row) == name


def test_a_row_read_without_the_assignee_columns_fails_loudly() -> None:
    """A query that forgot ROW_EXTRAS once made every search hit read as unassigned (S5-01)."""
    with pytest.raises(KeyError):
        row_assignee({})
