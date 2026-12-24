"""Long lists are drawn a page at a time, so a large dataset cannot freeze a page.

Measured with 20,000 items: drawing the Tree's "No parent" group in one go produced 279,000 DOM
nodes and a 620 ms long task. These checks keep the paging in place; the numbers are in
``claudedocs/audit-performance-web.md``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"


def test_the_tree_draws_items_without_a_parent_a_page_at_a_time() -> None:
    js = (STATIC / "graph.js").read_text(encoding="utf-8")
    page = re.search(r"TREE_PAGE = (\d+)", js)
    assert page and 0 < int(page.group(1)) <= 500
    # One level at a time from /tree, never the whole graph; each list ends with "N more".
    assert (
        "limit: TREE_PAGE" in js and "NM.server.graph.tree(" in js and "NM.server.graph.map()" in js
    )
    assert "data-more-loose" in js and "data-more-kids" in js and "data-more-top" in js
    assert "fetchKids(n.id, false)" in js


@pytest.mark.parametrize("name", ["upcoming.js", "reminders.js", "inbox.js"])
def test_lists_that_never_show_a_body_ask_for_compact_rows(name: str) -> None:
    js = (STATIC / name).read_text(encoding="utf-8")
    calls = re.findall(r'"(?:/api/v1/queries/(?:find-items|search)\?|is_task=)[^"]*"', js)
    listing = [c for c in calls if "limit=" in c or "order_by=" in c]
    assert listing, name
    for call in listing:
        assert "compact=true" in call, f"{name}: {call}"


def test_moving_the_task_cursor_fetches_only_where_it_stops() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    peek = js[js.index("function peek(id)") : js.index("function peekRelationships(id)")]
    assert "/relationships" not in peek
    assert "clearTimeout(peekTimer)" in peek and "setTimeout(" in peek


def test_the_notes_list_asks_for_previews_not_whole_notes() -> None:
    js = (STATIC / "notes.js").read_text(encoding="utf-8")
    assert 'findItemsPager("is_task=false&compact=true' in js


def test_the_projects_page_reads_per_project_figures_not_the_tasks_view() -> None:
    js = (STATIC / "admin.js").read_text(encoding="utf-8")
    assert "NM.server.tasks.byProject()" in js and "NM.server.tasks.view" not in js


def test_past_the_row_cap_the_tabs_use_the_servers_counts() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    # A paged list, or one the server already narrowed to a tab, counts every tab on the server.
    assert (
        '(state.data.next_cursor || state.data.tab !== "all") && state.data.tab_counts '
        "? state.data.tab_counts[t[0]]"
    ) in js
    assert '" · " + state.data.items.length + " of " + state.data.total + " loaded"' in js


def test_past_the_first_page_tasks_load_more_and_say_what_filters_cover() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    assert "{ cursor: cursor," in js and "NM.server.tasks.view(" in js
    assert "Load more (" in js and "Filters cover the " in js
    # A refresh re-reads as many pages as were already loaded.
    assert "readPages(want" in js


def test_the_tasks_list_draws_a_page_at_a_time() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    assert "rows = rows.slice(0, state.shown);" in js


def test_the_tasks_search_runs_on_the_server_after_a_pause() -> None:
    js = (STATIC / "tasks.js").read_text(encoding="utf-8")
    assert "q: state.q.trim()" in js
    # The search starts after a short pause, and the list only dims while the server answers.
    assert (
        "searched = state.q;\n    load(true).then(answered, answered);\n  }, NM.TYPING_PAUSE_MS);"
        in js
    )
    assert 'NM.dimWhile(document.getElementById("list"), load(true))' in js
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    assert ".is-searching {" in css
    # No local text filter left, and the "filters cover the loaded tasks" note is not about q.
    assert "indexOf(q) !== -1" not in js
    # Only what the browser still filters (a tab over an unnarrowed list) gets the note; the
    # source is asked of the server like the text and "mine" (B-B16 audit).
    assert "nextPage(localFilters())" in js
    assert (
        'function localFilters() { return state.tab !== "all" && state.data.tab === "all"; }'
    ) in js
    assert 'source: state.source !== "all" ? state.source : null' in js
    # Only the newest answer paints: NM.page owns that guard (tested in test_ds_helpers).
    assert "NM.page({" in js and "loadSeq" not in js


def test_the_tree_keeps_keyboard_focus_on_the_toggle_after_redrawing() -> None:
    js = (STATIC / "graph.js").read_text(encoding="utf-8")
    assert "host.querySelector('[data-toggle=\"' + keep + '\"]')" in js and "again.focus()" in js


def test_a_notes_filter_says_which_notes_it_read_and_links_to_the_full_search() -> None:
    js = (STATIC / "notes.js").read_text(encoding="utf-8")
    assert "Searched the ' + state.items.length + ' loaded notes." in js
    assert (
        '"/search?q=" + encodeURIComponent(state.q)'
        in js.replace("'", '"').replace(
            '/search?q=" + encodeURIComponent', '"/search?q=" + encodeURIComponent'
        )
        or "/search?q=' + encodeURIComponent(state.q)" in js
    )
    assert "pager.next" in js


def test_the_archive_author_chip_uses_the_shared_actor_helpers() -> None:
    js = (STATIC / "archive.js").read_text(encoding="utf-8")
    assert "NM.actorBadge(a)" in js and "NM.actorName(a)" in js
    assert '"You"' not in js
