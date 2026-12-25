# ruff: noqa: E501, RUF001
"""The shared page helpers in ds.js, run in node with a minimal browser stand-in."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from notesmcp.registry import lookup
from notesmcp.services.catalog import source_catalog_json
from tests.web import shared_client

DS = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "ds.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

HARNESS = Path(__file__).with_name("ds_harness.js")


def run_ds(
    expression: str,
    body: dict[str, str] | None = None,
    meta: dict[str, str] | None = None,
    extra: tuple[str, ...] = (),
) -> Any:
    """Evaluate ``expression`` with ``NM`` in scope after loading ds.js; returns its JSON.

    ``body`` sets attributes on <body> before ds.js loads (as the server renders them); ``meta``
    is the shell's meta elements by name, by default the source catalog the server renders.
    """
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(DS),
            "DS_EXPR": expression,
            "DS_BODY_ATTRS": json.dumps(body or {}),
            "DS_EXTRA": "|".join(str(DS.parent / name) for name in extra),
            "DS_META": json.dumps(
                {"source-catalog": source_catalog_json()} if meta is None else meta
            ),
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_unique_keys_differ_between_calls() -> None:
    keys = run_ds("[NM.uniqueKey(), NM.uniqueKey(), NM.uniqueKey()]")
    assert len(set(keys)) == 3 and all(len(k) >= 16 for k in keys)


@pytest.mark.parametrize(
    ("cell", "written"),
    [
        ("=HYPERLINK(1)", "'=HYPERLINK(1)"),
        ("+1+2", "'+1+2"),
        ("-2+3", "'-2+3"),
        ("@SUM(A1)", "'@SUM(A1)"),
        ("\tx", "'\tx"),
        ("\rx", '"\'\rx"'),
    ],
)
def test_a_csv_cell_a_spreadsheet_would_run_is_written_as_text(cell: str, written: str) -> None:
    assert run_ds(f"NM.csvCell({json.dumps(cell)})") == written


@pytest.mark.parametrize(
    ("cell", "written"),
    [("plain", "plain"), ("a, b", '"a, b"'), ('say "hi"', '"say ""hi"""'), (-3, "-3"), (None, "")],
)
def test_ordinary_csv_cells_are_kept(cell: object, written: str) -> None:
    assert run_ds(f"NM.csvCell({json.dumps(cell)})") == written


def test_csv_rows_end_with_a_newline() -> None:
    assert run_ds('NM.csv([["a", "=b"], [1, 2]])') == "a,'=b\n1,2\n"


def test_clip_never_cuts_an_emoji_in_half() -> None:
    clipped = run_ds('NM.clip("ab\U0001f600\U0001f600cd", 4)')
    assert clipped == "ab\U0001f600…"
    assert run_ds('NM.clip("short", 23)') == "short"


def test_every_csv_export_uses_the_shared_helper() -> None:
    static = DS.parent
    for name in ("admin.js", "insights.js"):
        text = (static / name).read_text(encoding="utf-8")
        assert "NM.downloadCsv(" in text and "text/csv" not in text, name


@pytest.mark.parametrize(
    "url", ["https://github.com/o/r/issues/1", "http://dev.azure.com/x?a=1", " HTTPS://x.y/ "]
)
def test_a_web_address_from_a_source_is_kept(url: str) -> None:
    assert run_ds(f"NM.safeUrl({json.dumps(url)})") == url.strip()


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        " JavaScript:alert(1)",
        "data:text/html,<script>x</script>",
        "vbscript:x",
        "//evil.example/x",
        "/item/1",
        "mailto:a@b.c",
        "https://x.y/\nz",
        "",
        None,
    ],
)
def test_any_other_link_from_a_source_is_dropped(url: object) -> None:
    assert run_ds(f"NM.safeUrl({json.dumps(url)})") == ""


def test_the_item_page_puts_external_links_through_the_shared_helper() -> None:
    item = (DS.parent / "item.js").read_text(encoding="utf-8")
    assert "NM.esc(view.external_url)" not in item and "NM.esc(v.external_url)" not in item
    assert item.count("NM.safeUrl(") >= 2


def test_linked_item_titles_are_plain_text_on_every_page() -> None:
    for script in sorted(DS.parent.glob("*.js")):
        source = script.read_text(encoding="utf-8")
        assert not re.search(r"NM\.esc\([^)]*item_title", source), script.name


def test_long_side_lists_on_the_item_page_are_capped() -> None:
    item = (DS.parent / "item.js").read_text(encoding="utf-8")
    for host in ("linked-in", "linked-out", "mentioned", "children", "holds"):
        assert f'capped("{host}"' in item, host
    assert "Show all " in item


_PAGES = """(function () {
  const rows = Array.from({ length: 5 }, (_, i) => "r" + i), calls = [];
  const fetchPage = (token) => { calls.push(token); const at = token || 0;
    return Promise.resolve({ items: rows.slice(at, at + 2),
      next: at + 2 < rows.length ? at + 2 : null, total: rows.length }); };
  return { p: NM.pager(fetchPage), calls, rows };
})()"""


def test_the_pager_shows_how_many_are_left_and_loads_the_rest() -> None:
    out = run_ds(
        f"(() => {{ const t = {_PAGES}; const seen = [];"
        " return t.p.load().then(() => { seen.push(t.p.footer()); return t.p.more(); })"
        ".then(() => t.p.more()).then(() => ({ items: t.p.items, footer: t.p.footer(), seen,"
        " calls: t.calls })); })()"
    )
    assert out["items"] == ["r0", "r1", "r2", "r3", "r4"]
    assert "Showing the first 2 of 5" in out["seen"][0] and "data-load-more" in out["seen"][0]
    assert out["footer"] == "" and out["calls"] == [None, 2, 4]


def test_a_refresh_keeps_the_rows_already_loaded() -> None:
    out = run_ds(
        f"(() => {{ const t = {_PAGES};"
        " return t.p.load().then(() => t.p.more()).then(() => t.p.load())"
        ".then(() => ({ n: t.p.items.length, calls: t.calls })); })()"
    )
    assert out == {"n": 4, "calls": [None, 2, None, 2]}


def test_a_list_that_fits_one_page_has_no_footer() -> None:
    out = run_ds(
        "NM.pager(() => Promise.resolve({ items: [1, 2], next: null })).load()"
        ".then((p) => [p.items, p.footer()])"
    )
    assert out == [[1, 2], ""]


def test_a_filtered_item_pager_reads_on_until_it_has_a_page_of_kept_rows() -> None:
    out = run_ds(
        "(() => { const urls = [];"
        " const rows = Array.from({ length: 7 }, (_, i) => ({ id: i, keep: i > 3 }));"
        " NM.api = (url) => { urls.push(url);"
        r" const at = Number((url.match(/cursor=(\d+)/) || [0, 0])[1]);"
        " return Promise.resolve({ items: rows.slice(at, at + 2),"
        " next_cursor: at + 2 < rows.length ? String(at + 2) : null }); };"
        " const p = NM.findItemsPager('a=1', 2, (r) => r.keep);"
        " return p.load().then(() => ({ ids: p.items.map((r) => r.id), next: p.next, urls })); })()"
    )
    assert out["ids"] == [4, 5] and out["next"] == "6"
    assert out["urls"][0] == "/api/v1/queries/find-items?a=1&limit=2"
    assert len(out["urls"]) == 3


@pytest.mark.parametrize("name", ["notes.js", "archive.js", "upcoming.js"])
def test_long_item_lists_page_through_the_shared_pager(name: str) -> None:
    text = (DS.parent / name).read_text(encoding="utf-8")
    assert "NM.findItemsPager(" in text and "pager.footer()" in text
    assert "NM.wireLoadMore(" in text


def test_the_tags_page_pages_through_every_tag() -> None:
    text = (DS.parent / "admin.js").read_text(encoding="utf-8")
    assert "NM.pager(" in text and "tagPager.footer()" in text and "d.next_cursor" in text
    assert "{ body: { offset: 0 } }" not in text


@pytest.mark.parametrize(
    ("zone", "day"),
    [("Asia/Kolkata", "2026-11-24"), ("UTC", "2026-11-23"), ("America/Los_Angeles", "2026-11-23")],
)
def test_a_due_instant_falls_on_the_servers_calendar_day(zone: str, day: str) -> None:
    assert run_ds(f'NM.ymdIn("{zone}", new Date("2026-11-23T20:00:00Z"))') == day


def test_the_server_zone_comes_from_nav_counts_and_defaults_to_utc() -> None:
    out = run_ds(
        "(() => { let calls = 0; NM.api = () => { calls++; return Promise.resolve({}); };"
        " return NM.serverZone().then((z) => NM.serverZone().then((z2) => [z, z2, calls])); })()"
    )
    assert out == ["UTC", "UTC", 1]


def test_upcoming_reads_days_in_the_server_zone_not_the_browsers() -> None:
    text = (DS.parent / "upcoming.js").read_text(encoding="utf-8")
    assert "NM.serverZone()" in text and "NM.ymdIn(zone" in text
    assert "toISOString" not in text and "startOfDay(new Date())" not in text


def test_a_second_toast_keeps_the_first_ones_undo() -> None:
    out = run_ds(
        "(() => { let undone = 0; NM.toast('Archived 2 tasks', () => undone++); NM.toast('Saved');"
        " const stack = document.body.children[0];"
        " const first = stack.children[0], button = first.children[1];"
        " button.on_click(); const during = stack.children.length;"
        " return new Promise((done) => setTimeout(() => done([during, stack.children.length,"
        " first.children[0].textContent, button.textContent, undone]), 250)); })()"
    )
    # the closed toast fades for 120 ms before it leaves, so it is still there right after the click
    assert out == [2, 1, "Archived 2 tasks", "Undo", 1]


def test_identical_toasts_group_and_one_undo_runs_every_action() -> None:
    out = run_ds(
        "(() => { let undone = 0; for (let i = 0; i < 5; i++) NM.toast('Completed', () => undone++);"
        " const stack = document.body.children[0], toast = stack.children[0];"
        " toast.children[1].on_click();"
        " return new Promise((done) => setTimeout(() =>"
        "  done([stack.children.length, toast.children[0].textContent, undone]), 0)); })()"
    )
    assert out == [1, "Completed ×5", 5]


def test_a_grouped_undo_runs_newest_first_one_after_another() -> None:
    # Two undone changes to one field (A to B, B to C) put back in reverse: A to B must land before B to C.
    out = run_ds(
        "(() => { const seen = [];"
        " const later = (name) => () => { seen.push(name + ' start');"
        "  return new Promise((ok) => setTimeout(() => { seen.push(name + ' end'); ok(); }, 5)); };"
        " NM.toast('Undone: Plan', later('B to C')); NM.toast('Undone: Plan', later('A to B'));"
        " document.body.children[0].children[0].children[1].on_click();"
        " return new Promise((done) => setTimeout(() => done(seen), 50)); })()"
    )
    assert out == ["A to B start", "A to B end", "B to C start", "B to C end"]


def test_an_undo_that_fails_reports_why() -> None:
    out = run_ds(
        "(() => { const seen = []; NM.reportError = (err) => seen.push(err.message);"
        " NM.toast('Put under Epic: Task', () => Promise.reject(new Error('parent_id: send null to clear it')));"
        " document.body.children[0].children[0].children[1].on_click();"
        " return new Promise((done) => setTimeout(() => done(seen), 0)); })()"
    )
    assert out == ["parent_id: send null to clear it"]


def test_different_messages_do_not_group() -> None:
    out = run_ds(
        "(() => { NM.toast('Completed'); NM.toast('Archived'); NM.toast('Completed');"
        " return document.body.children[0].children.map((t) => t.children[0].textContent); })()"
    )
    assert out == ["Completed", "Archived", "Completed"]


def test_every_toast_has_a_close_button_that_removes_it_after_the_fade() -> None:
    out = run_ds(
        "(() => { NM.toast('Saved'); const stack = document.body.children[0], toast = stack.children[0];"
        " const x = toast.children[toast.children.length - 1]; x.on_click();"
        " const leaving = toast.classList.contains('leaving');"
        " return new Promise((done) => setTimeout(() => done([x.attrs['aria-label'], leaving, stack.children.length]), 250)); })()"
    )
    assert out == ["Dismiss", True, 0]


def test_escape_closes_the_newest_toast_only() -> None:
    out = run_ds(
        "(() => { NM.toast('first'); NM.toast('second');"
        " listeners.keydown.forEach((fn) => fn({ key: 'Escape' }));"
        " return new Promise((done) => setTimeout(() => done(document.body.children[0].children.map((t) => t.children[0].textContent)), 250)); })()"
    )
    assert out == ["first"]


def test_the_timing_spec_is_one_object_with_longer_time_for_a_toast_with_an_action() -> None:
    out = run_ds("NM.TOAST_TIMING")
    assert out == {"plain": 4000, "action": 8000, "exit": 120}


def test_toasts_stop_at_three_and_drop_the_oldest() -> None:
    """The oldest leaves through its exit (still there, leaving), then is gone after the fade."""
    out = run_ds(
        "(() => { ['a', 'b', 'c', 'd'].forEach((m) => NM.toast(m));"
        " const stack = document.body.children[0];"
        " const leaving = stack.children.filter((t) => t.nmLeaving).map((t) => t.children[0].textContent);"
        " return new Promise((done) => setTimeout(() => done([leaving,"
        " stack.children.map((t) => t.children[0].textContent)]), 250)); })()"
    )
    assert out == [["a"], ["b", "c", "d"]]


def test_a_toast_action_can_be_named() -> None:
    out = run_ds(
        "(() => { NM.toast('Session ended', () => {}, 'Sign in');"
        " return document.body.children[0].children[0].children[1].textContent; })()"
    )
    assert out == "Sign in"


_SESSION_ENDED = (
    "globalThis.fetch = () => Promise.resolve({ ok: false, status: 401,"
    " text: () => Promise.resolve(JSON.stringify({ code: 'session_required' })) });"
)


def test_an_ended_session_says_so_first_then_sends_the_browser_to_sign_in_and_back() -> None:
    out = run_ds(
        f"(() => {{ {_SESSION_ENDED}"
        " return NM.api('/api/v1/settings/security').catch((e) => {"
        " const toast = document.body.children[0].children[0];"
        " const early = window.assigned.slice();"
        " return new Promise((done) => setTimeout(() => done([e.status, e.code,"
        " toast.children[0].textContent, early, window.assigned]), 1900)); }); })()"
    )
    assert out == [
        401,
        "session_required",
        "Session ended · Sign in",
        [],
        ["/settings/login?next=%2Fnotes%3Fx%3D1"],
    ]


def test_an_ended_session_never_navigates_away_from_unsaved_text() -> None:
    out = run_ds(
        f"(() => {{ {_SESSION_ENDED} NM.unsaved = () => true;"
        " return NM.api('/api/ui/nav/counts').catch(() => {"
        " const toast = document.body.children[0].children[0];"
        " const before = window.assigned.slice(); toast.children[1].on_click();"
        " return [before, toast.children[1].textContent, window.assigned]; }); })()"
    )
    assert out == [[], "Sign in", ["/settings/login?next=%2Fnotes%3Fx%3D1"]]


@pytest.mark.parametrize(("dirty", "blocked"), [(True, True), (False, False)])
def test_leaving_the_page_asks_only_while_there_is_unsaved_text(dirty: bool, blocked: bool) -> None:
    out = run_ds(
        f"(() => {{ NM.unsaved = () => {json.dumps(dirty)}; let stopped = false;"
        " listeners.beforeunload.forEach((fn) => fn({ preventDefault() { stopped = true; } }));"
        " return stopped; })()"
    )
    assert out is blocked


def test_a_draft_is_kept_until_cleared() -> None:
    out = run_ds(
        "(() => { NM.draft.set('n1', { body: 'b', base: 't' }); const kept = NM.draft.get('n1');"
        " NM.draft.clear('n1'); return [kept, NM.draft.get('n1'), NM.draft.get('other')]; })()"
    )
    assert out == [{"body": "b", "base": "t"}, None, None]


@pytest.mark.parametrize("name", ["notes.js", "item.js"])
def test_text_editors_keep_a_draft_and_guard_unsaved_text(name: str) -> None:
    text = (DS.parent / name).read_text(encoding="utf-8")
    assert "NM.unsaved = " in text and "NM.draft.set(" in text and "NM.draft.clear(" in text


def test_a_refused_write_has_a_readable_verb() -> None:
    assert run_ds("[NM.TRIED.mark_done, NM.TRIED.update_item, NM.TRIED.nothing]") == [
        "complete",
        "edit",
        None,
    ]


def test_bulk_calls_run_at_most_four_at_a_time_and_report_each_outcome() -> None:
    out = run_ds(
        "(() => { let live = 0, peak = 0; const ids = Array.from({ length: 10 }, (_, i) => i);"
        " return NM.eachLimited(ids, (id) => { live++; peak = Math.max(peak, live);"
        " return new Promise((ok, no) => setTimeout(() => { live--;"
        " id % 3 === 0 ? no(new Error('busy ' + id)) : ok(); }, 5)); })"
        ".then((r) => ({ peak, ok: r.ok.sort((a, b) => a - b),"
        " failed: r.failed.map((f) => [f.id, f.error.message])"
        ".sort((a, b) => a[0] - b[0]) })); })()"
    )
    assert out["peak"] == 4
    assert out["ok"] == [1, 2, 4, 5, 7, 8]
    assert out["failed"] == [[0, "busy 0"], [3, "busy 3"], [6, "busy 6"], [9, "busy 9"]]


def test_an_empty_bulk_selection_does_nothing() -> None:
    assert run_ds("NM.eachLimited([], () => { throw new Error('x'); })") == {"ok": [], "failed": []}


@pytest.mark.parametrize("name", ["tasks.js", "archive.js", "inbox.js"])
def test_bulk_actions_go_through_the_shared_limited_runner(name: str) -> None:
    text = (DS.parent / name).read_text(encoding="utf-8")
    assert "NM.itemActions." in text and "allSettled" not in text
    assert "Promise.all(ids.map" not in text


def test_bulk_undo_replays_only_the_ids_that_changed() -> None:
    actions = (DS.parent / "itemactions.js").read_text(encoding="utf-8")
    assert "actions.bulk({ action: back.action }, undoable)" in actions
    assert "Promise.all(ids.map" not in actions


# --- row declutter: source chips, tags, titles, change sentences --------------------------------


@pytest.mark.parametrize(
    ("source", "body", "shown"),
    [
        ("local", {"data-sources": "local"}, False),
        ("github", {"data-sources": "local,github"}, True),
        ("github", {}, False),
        # A disconnected source keeps its items: they differ from the one connected source.
        ("github", {"data-sources": "local"}, True),
    ],
)
def test_a_source_chip_shows_only_when_it_tells_rows_apart(
    source: str, body: dict[str, str], shown: bool
) -> None:
    out = run_ds(f'NM.srcTag("{source}")', body)
    assert ("src-tag" in out) is shown


def test_the_source_list_comes_from_the_page_before_any_request() -> None:
    assert run_ds("NM.sourceNames", {"data-sources": "local,todoist"}) == ["local", "todoist"]


@pytest.mark.parametrize(
    ("tags", "text"),
    [([], ""), (["a"], "#a"), (["a", "b"], "#a #b"), (["a", "b", "c", "d"], "#a #b +2")],
)
def test_a_tag_line_shows_two_tags_then_a_count(tags: list[str], text: str) -> None:
    html = run_ds(f"NM.tagLine({json.dumps(tags)}, 2)")
    assert " ".join(part for part in re.sub(r"<[^>]+>", " ", html).split()) == text


def test_a_tag_line_escapes_tag_names() -> None:
    assert "<b>" not in run_ds('NM.tagLine(["<b>"], 2)')


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        ("Todoist on mobile ([Watch](https://youtu.be/3VVTwfjs))", "Todoist on mobile (Watch)"),
        ("Read **this** `now`", "Read this now"),
        ("See [[Plan|the plan]]", "See the plan"),
        ("#1 priority: 2. draft", "#1 priority: 2. draft"),
        ("a <script> & b", "a &lt;script&gt; &amp; b"),
        ("  spaced\n out  ", "spaced out"),
    ],
)
def test_a_row_title_is_plain_escaped_text(title: str, shown: str) -> None:
    assert run_ds(f"NM.title({json.dumps(title)})") == shown


def test_an_empty_title_uses_the_fallback() -> None:
    assert run_ds('[NM.title(null, "(untitled)"), NM.title("", "x")]') == ["(untitled)", "x"]


DUE = "2026-11-27T17:00:00+05:30"


@pytest.mark.parametrize(
    ("diff", "sentences"),
    [
        ({"__created__": [None, "Call Sam"]}, ["Created"]),
        ({"done": [False, True], "done_at": [None, DUE]}, ["Marked done"]),
        ({"done": [True, False]}, ["Reopened"]),
        ({"body": ["old", "new text"]}, ["Edited the note"]),
        (
            {"body": ["- [ ] buy milk\n- [ ] buy milk", "- [ ] buy milk\n- [x] buy milk"]},
            ["Ticked “buy milk”"],
        ),
        (
            {"body": ["intro\n  1. [X] **call** Sam", "intro\n  1. [ ] **call** Sam"]},
            ["Unticked “call Sam”"],
        ),
        ({"body": ["- [ ] a\n- [ ] b", "- [x] a\n- [x] b"]}, ["Edited the note"]),
        ({"body": ["- [ ] a", "- [x] a, done"]}, ["Edited the note"]),
        ({"priority": [None, "high"]}, ["Priority set to High"]),
        ({"priority": ["low", "high"]}, ["Priority changed from Low to High"]),
        ({"priority": ["high", None]}, ["Priority removed, was High"]),
        ({"tags": [["a"], ["a", "b"]]}, ["Tagged #b"]),
        ({"tags": [["a", "b"], ["b"]]}, ["Untagged #a"]),
        ({"due_at": ["old", None]}, ["Due date removed"]),
        ({"snoozed_until": [DUE, None]}, ["Woken from snooze"]),
        ({"title": ["Old", "New [x](http://y)"]}, ["Renamed to “New x”"]),
        ({"archived": [False, True]}, ["Archived"]),
        ({"pinned": [False, True]}, ["Pinned"]),
        ({"pinned": [True, False]}, ["Unpinned"]),
        ({"repeat": [None, "weeks:2"]}, ["Set to repeat"]),
        ({"repeat": ["weeks:2", None]}, ["No longer repeats"]),
        ({"plan": [{"day": "2026-01-02", "evening": False}, None]}, ["Plan removed"]),
        # A value that is not a date still reads as a sentence; it never blanks the Review list.
        ({"due_at": [None, "new"]}, ["Due date changed"]),
        ({"due_at": [False, True]}, ["Due date changed"]),
        ({"snoozed_until": ["old", "new"]}, ["Snoozed"]),
    ],
)
def test_a_change_reads_as_sentences(diff: dict[str, Any], sentences: list[str]) -> None:
    assert run_ds(f"NM.diff({json.dumps(diff)}, {{}})") == sentences


def test_a_value_that_is_not_a_date_has_no_day() -> None:
    assert run_ds('[NM.day("new"), NM.day(true), NM.day("2026-13-45")]') == ["", "", ""]


def test_a_value_that_is_not_a_time_has_no_age() -> None:
    # It read "NaN d ago" beside the row.
    assert run_ds('[NM.ago("new"), NM.ago("2026-13-45T10:00:00Z"), NM.ago(null)]') == ["", "", ""]


def test_a_date_change_is_a_day_never_a_timestamp() -> None:
    out = run_ds(
        f'NM.diff({{"due_at": [null, "{DUE}"], "snoozed_until": [null, "{DUE}"], "due": ["{DUE}", "{DUE}"]}})'
    )
    assert out[0].startswith("Due set to ") and out[1].startswith("Snoozed until ")
    assert out[2].startswith("Due changed to ")
    for line in out:
        assert not re.search(r"\d{4}-\d{2}-\d{2}|T\d{2}:|_", line), line


def test_a_moved_or_removed_due_date_names_the_day_it_had() -> None:
    days = ["2024-03-06T12:00:00+00:00", "2024-03-20T12:00:00+00:00"]
    pairs = json.dumps([[days[0], days[1]], [days[0], None], [days[0], days[0]]])
    was, now = (run_ds(f'NM.day("{d}")') for d in days)
    assert run_ds(f"{pairs}.map(function (p) {{ return NM.diff({{ due_at: p }})[0]; }})") == [
        f"Due changed from {was} to {now}",
        f"Due date removed, was {was}",
        f"Due changed to {was}",
    ]


def test_an_unknown_field_is_named_in_words_not_as_a_key() -> None:
    out = run_ds('NM.diff({"story_points": [1, 3]})')
    assert out == ["Story points changed to 3"]


def test_a_plan_reads_as_a_day_and_its_evening() -> None:
    out = run_ds('NM.diff({"plan": [null, {"day": "2026-01-02", "evening": true}]})')
    assert out[0].startswith("Planned for ") and out[0].endswith(" evening")
    assert not re.search(r"\d{4}-\d{2}-\d{2}", out[0])


@pytest.mark.parametrize(
    ("op", "verb"),
    [
        ("pin_item", "pinned"),
        ("unpin_item", "unpinned"),
        ("set_priority", "changed the priority of"),
        ("set_plan", "planned"),
        ("set_repeat", "changed the repeat of"),
        ("set_remote_repeat", "changed the repeat of"),
    ],
)
def test_the_settings_writes_have_verbs(op: str, verb: str) -> None:
    assert run_ds(f'NM.verb("{op}")') == verb


def test_one_verb_list_names_every_operation() -> None:
    assert run_ds('[NM.verb("mark_done"), NM.verb("set_due"), NM.verb("brand_new_op")]') == [
        "completed",
        "changed the due date of",
        "brand new op",
    ]


@pytest.mark.parametrize(
    ("item", "text"),
    [
        ({"title": "Call [Sam](http://x)", "is_task": True}, "Added to Inbox: Call Sam"),
        ({"title": "Pay rent", "is_task": True, "due_at": DUE}, "Added: Pay rent"),
        ({"title": "Trip ideas", "is_task": False}, "Added to Notes: Trip ideas"),
    ],
)
def test_a_capture_confirms_where_the_item_went(item: dict[str, Any], text: str) -> None:
    assert run_ds(f"NM.addedText({json.dumps(item)})") == text


def test_a_capture_into_a_project_names_the_project() -> None:
    item = {"title": "Fix retry", "is_task": True, "project_id": "p1"}
    assert (
        run_ds(f'NM.addedText({json.dumps(item)}, "Data › API")')
        == "Added to Data › API: Fix retry"
    )


def test_the_new_item_dialog_can_file_into_a_project_and_starts_in_the_current_one() -> None:
    shell = (DS.parents[1] / "templates" / "shell.html").read_text(encoding="utf-8")
    assert re.search(r'<select class="field[^"]*" name="project"', shell)
    assert "projectId: projectId || null" in shared_client.text()


def test_the_activity_and_review_pages_share_the_one_formatter() -> None:
    static = DS.parent
    # Activity, Review and an item's History all say a change through NM.diff (or NM.diffLine).
    for name in ("admin.js", "inbox.js", "item.js"):
        text = (static / name).read_text(encoding="utf-8")
        shared = "NM.diff(" in text or "NM.diffLine(" in text
        assert shared and "var VERB" not in text and "fieldLabel" not in text, name


# --- round 2: badge words, grouped repeats, recent items ----------------------------------------


@pytest.mark.parametrize(
    ("key", "n", "label"),
    [
        ("inbox", 3, "3 to sort"),
        ("review", 1, "1 change to review"),
        ("review", 6, "6 changes to review"),
        # Today counts overdue and due-today tasks: the words Android's badge uses.
        ("today", 1, "1 needs action"),
        ("today", 931, "931 need action"),
        ("agents", 2, "2 to approve"),
        ("notes", 0, ""),
    ],
)
def test_a_nav_badge_has_words_for_screen_readers(key: str, n: int, label: str) -> None:
    assert run_ds(f"NM.countLabel({json.dumps(key)}, {n})") == label


def test_more_than_three_repeats_in_a_row_become_one_group() -> None:
    out = run_ds(
        'NM.groupRepeats(["a","a","a","a","a","b","c","c","c"], function (x) { return x; })'
        ".map(function (g) { return [g.key, g.items.length]; })"
    )
    assert out == [["a", 5], ["b", 1], ["c", 1], ["c", 1], ["c", 1]]


def test_recent_items_are_newest_first_unique_and_at_most_six() -> None:
    out = run_ds(
        "(() => { const m = new Map(); const st = { getItem: (k) => m.has(k) ? m.get(k) : null,"
        " setItem: (k, v) => m.set(k, v) }; const r = NM.recentItems(st);"
        " for (let i = 0; i < 8; i++) r.add({ id: 'i' + i, title: '[T' + i + '](http://x)', is_task: true });"
        " r.add({ id: 'i3', title: 'again', is_task: false });"
        " return r.list().map((x) => x.id + ':' + x.title); })()"
    )
    assert out == ["i3:again", "i7:T7", "i6:T6", "i5:T5", "i4:T4", "i2:T2"]


@pytest.mark.parametrize(
    ("name", "mime", "kind"),
    [
        ("spec.pdf", "application/pdf", "PDF"),
        ("shot.png", "image/png", "PNG image"),
        ("export.csv", "application/octet-stream", "CSV"),
        ("config.JSON", "application/octet-stream", "JSON"),
        ("bundle.zip", "application/octet-stream", "ZIP"),
        ("Makefile", "application/octet-stream", "File"),
    ],
)
def test_a_file_is_named_by_what_it_is(name: str, mime: str, kind: str) -> None:
    assert run_ds(f"NM.fileKind({json.dumps(name)}, {json.dumps(mime)})") == kind


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("notes.txt", True),
        ("README.md", True),
        ("page.html", True),
        ("icon.svg", True),
        ("a.csv", True),
        ("report.docx", False),
        ("bundle.zip", False),
        ("noext", False),
    ],
)
def test_text_files_are_the_ones_the_viewer_shows_as_text(name: str, text: bool) -> None:
    assert run_ds(f"NM.isTextFile({json.dumps(name)})") is text


def test_the_attachment_picker_is_a_button_and_files_can_be_dropped_or_pasted() -> None:
    page = (DS.parents[1] / "templates" / "itempage.html").read_text(encoding="utf-8")
    script = (DS.parent / "attachments.js").read_text(encoding="utf-8")
    assert '<button type="button" class="btn" id="att-add">Add file</button>' in page
    assert '<label class="btn" for="att-file"' not in page
    for event in ('"drop"', '"paste"', '"dragover"'):
        assert event in script, event


def test_removing_an_attachment_asks_first_and_names_the_file() -> None:
    script = (DS.parent / "attachments.js").read_text(encoding="utf-8")
    assert "data-att-ask" in script and "Delete for good" in script
    assert 'NM.toast("Removed: "' in script


PROJECTS = [
    {"id": "m1", "name": "Milestone 1", "parent_id": "e1"},
    {"id": "p", "name": "Payments", "parent_id": None},
    {"id": "e1", "name": "API Q1", "parent_id": "p"},
    {"id": "a", "name": "Auth", "parent_id": None},
    {"id": "e2", "name": "API Q1", "parent_id": "a"},
    {"id": "o", "name": "Orphan", "parent_id": "gone"},
]


def test_projects_come_in_tree_order_with_their_full_path() -> None:
    rows = run_ds(
        f"NM.projectTree({json.dumps(PROJECTS)}).map(function (e) {{ return [e.path, e.depth]; }})"
    )
    assert rows == [
        ["Auth", 0],
        ["Auth › API Q1", 1],
        ["Orphan", 0],
        ["Payments", 0],
        ["Payments › API Q1", 1],
        ["Payments › API Q1 › Milestone 1", 2],
    ]


def test_a_project_picker_labels_each_option_by_path_and_escapes_names() -> None:
    html = run_ds(
        'NM.projectOptions([{id: "x", name: "<b>", parent_id: null}, {id: "y", name: "Q1", parent_id: "x"}], "y")'
    )
    assert html == (
        '<option value="x">&lt;b&gt;</option><option value="y" selected>&lt;b&gt; › Q1</option>'
    )


@pytest.mark.parametrize("name", ["projectactions.js", "graph.js"])
def test_every_project_picker_names_projects_by_path(name: str) -> None:
    source = (DS.parent / name).read_text(encoding="utf-8")
    assert "NM.projectOptions(" in source
    assert not re.search(r"<option value=\"' \+ [\w.()]*id[^;]*NM\.esc\(p\.name\)", source)


def test_the_inbox_has_no_inline_project_select_and_moves_through_the_palette() -> None:
    source = (DS.parent / "inbox.js").read_text(encoding="utf-8")
    assert "data-move-open" in source and 'runPaletteAction("move")' in source
    assert "data-move=" not in source


def test_the_projects_list_and_the_project_page_share_one_dialog() -> None:
    actions = (DS.parent / "projectactions.js").read_text(encoding="utf-8")
    assert "NM.server.projects.create(" in actions and "NM.server.projects.update(" in actions
    for page in ("admin.js", "project.js"):
        source = (DS.parent / page).read_text(encoding="utf-8")
        for call in ("rename", "move", "archive"):
            assert f"NM.projectActions.{call}(" in source
        assert "NM.server.projects.update(" not in source


def test_the_map_draws_a_bounded_number_of_cards_that_screen_readers_can_reach() -> None:
    graph = (DS.parent / "graph.js").read_text(encoding="utf-8")
    assert "var MAX_CARDS = 120;" in graph and "related.length > MAX_CARDS" in graph
    assert (
        'aria-label="Dependency map"' in graph
        and 'role="img" aria-label="Dependency map"' not in graph
    )


def test_a_project_page_shows_its_path_sub_projects_and_add_above_the_list() -> None:
    page = (DS.parents[1] / "templates" / "projectpage.html").read_text(encoding="utf-8")
    script = (DS.parent / "project.js").read_text(encoding="utf-8")
    assert page.index('id="add-task"') < page.index('<div id="tasks">')
    assert 'id="crumbs"' in page and 'id="sub-sec" hidden' in page
    # The path and sub-projects come with the project's own view, not a read of every project.
    assert "place(d.project)" in script and '$("sub-sec").hidden = !p.children.length' in script
    # Only the Move picker, opened on demand, reads every project.
    move = script.index("function moveProject(")
    assert script.count("projects.all(") == 1
    assert move < script.index("projects.all(") < script.index("NM.projectActions.move(")


def test_the_tasks_bulk_bar_offers_move_due_and_tag_on_the_selection() -> None:
    page = (DS.parents[1] / "templates" / "tasks.html").read_text(encoding="utf-8")
    tasks = (DS.parent / "tasks.js").read_text(encoding="utf-8")
    for action in ("move", "due", "tag"):
        assert f'data-pal="{action}"' in page, action
    assert "NM.runPaletteAction(pal.getAttribute" in tasks


@pytest.mark.parametrize(
    ("change", "name", "badge"),
    [
        ({"actor_kind": "agent", "actor": "claude"}, "claude", "AI"),
        ({"actor_kind": "system", "actor": "system"}, "NotesMCP", "NM"),
        ({"actor_kind": "source", "actor": "Todoist"}, "Todoist", "TO"),
    ],
)
def test_a_change_is_labelled_by_the_kind_of_actor(
    change: dict[str, str], name: str, badge: str
) -> None:
    out = run_ds(f"[NM.actorName({json.dumps(change)}), NM.actorBadge({json.dumps(change)})]")
    assert out[0] == name and f">{badge}</span>" in out[1]


@pytest.mark.parametrize(
    "change",
    [
        {"actor_kind": "person", "actor": "my phone"},
        {"actor": "local"},  # an older row without a kind is also yours
    ],
)
def test_your_own_change_has_an_empty_badge_slot_not_yo(change: dict[str, str]) -> None:
    # "YO" beside "You" said the same thing twice; the slot keeps the row's text in line.
    out = run_ds(f"[NM.actorName({json.dumps(change)}), NM.actorBadge({json.dumps(change)})]")
    assert out[0] == "You"
    assert out[1] == '<span class="who self" aria-hidden="true"></span>', out[1]


def test_a_parent_change_reads_as_a_sentence_in_history_and_activity() -> None:
    # set_parent had no sentence, so the item page fell back to "set parent" and Activity to "set parent".
    item = (DS.parent / "item.js").read_text(encoding="utf-8")
    ops = re.search(r"var OPS = (\{.*?\});", item)
    assert ops, "item.js has no OPS table"
    assert run_ds(f"({ops.group(1)}).set_parent") == "changed the parent"
    assert run_ds('NM.verb("set_parent")') == "changed the parent of"


def test_a_toast_reserves_room_under_the_page_while_it_shows() -> None:
    room = run_ds(
        "(() => { const read = () => document.documentElement.style.props['--toast-clearance'];"
        " const none = read(); NM.toast('Added to Inbox: Row', () => {}); const one = read();"
        " NM.toast('Another'); return [none, one, read()]; })()"
    )
    assert room[0] is None and room[1] == "72px" and room[2] == "72px"


def test_a_summary_event_counts_as_every_change_it_stands_for() -> None:
    count = run_ds(
        "(NM.live.refreshers.push(function () {}), NM.onServerChange(5), NM.onServerChange(), "
        "NM.pendingChanges())"
    )
    assert count == 6


_BOOT = (
    "(globalThis.EventSource = function () { this.addEventListener = function () {}; this.close = function () {}; }, "
    "globalThis.MutationObserver = function () { this.observe = function () {}; }, "
    "globalThis.fetch = function () { return new Promise(function () {}); }, "
    "listeners.DOMContentLoaded.forEach(function (f) { f(); }), "
)


def test_a_page_with_no_list_does_not_count_changes() -> None:
    refreshers = run_ds(_BOOT + "NM.live.refreshers.length)")
    assert refreshers == 0, "only a page that lists things registers a refresher"


def test_a_page_restored_from_the_back_forward_cache_refreshes_once() -> None:
    calls = run_ds(
        _BOOT + "(function () { var n = 0; NM.live.refreshers.push(function () { n += 1; }); "
        "listeners.pageshow.forEach(function (f) { f({ persisted: true }); }); return n; })())"
    )
    assert calls == 1


def test_overdue_text_is_built_in_one_place() -> None:
    static = DS.parent
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(static.glob("*.js"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "days overdue" in line and "overdueLabel" not in line and "days === 1" not in line
    ]
    assert offenders == []


@pytest.mark.parametrize(
    ("target", "typing"),
    [
        ("{tagName: 'SELECT'}", True),
        ("{tagName: 'TEXTAREA'}", True),
        ("{tagName: 'INPUT', type: 'text'}", True),
        ("{tagName: 'DIV', isContentEditable: true}", True),
        ("{tagName: 'INPUT', type: 'checkbox'}", False),
        ("{tagName: 'BUTTON'}", False),
    ],
)
def test_is_typing_knows_every_kind_of_field(target: str, typing: bool) -> None:
    assert run_ds(f"NM.isTyping({{ target: {target} }})") is typing


def test_no_page_hand_writes_its_own_typing_check() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name != "settings.js"  # its check is "is a field focused", not a key handler
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if 'tagName === "TEXTAREA"' in line or "INPUT|TEXTAREA|SELECT" in line
    ]
    assert offenders == ["ds.js:" + offenders[0].split(":")[1]], offenders


def test_every_source_takes_its_name_and_short_code_from_the_catalog() -> None:
    names = [entry.name for entry in lookup.catalog()]
    shown = run_ds(
        f"{json.dumps(names)}.map(function (n) {{ return [NM.srcName(n), NM.srcCode(n)]; }})"
    )
    assert shown == [[entry.title, entry.short_code] for entry in lookup.catalog()]


def test_the_local_source_reads_as_local_notes() -> None:
    assert run_ds("NM.srcName('local')") == "Local notes"


def test_the_source_chip_no_longer_carries_the_id_which_shows_on_its_own() -> None:
    tags = run_ds(
        "[NM.srcTag('github'), NM.srcTag('github', 'https://github.com/o/r/issues/4')]",
        {"data-sources": "local,github"},
    )
    assert all("#" not in tag.split(">", 1)[1] for tag in tags)
    assert 'href="https://github.com/o/r/issues/4"' in tags[1]


@pytest.mark.parametrize("ref", ["#123", "repo#42", "AB#1234"])
def test_an_item_id_reads_as_people_quote_it_and_is_never_translated(ref: str) -> None:
    out = run_ds(f"NM.refTag({json.dumps(ref)})")
    assert out == f'<span class="item-ref mono" translate="no">{ref}</span>'


def test_an_item_without_an_id_shows_nothing() -> None:
    assert run_ds("[NM.refTag(null), NM.refTag('')]") == ["", ""]


def test_without_the_catalog_a_source_is_its_raw_name_and_nothing_throws() -> None:
    out = run_ds(
        "[NM.srcName('github'), NM.srcCode('github'), NM.srcTag('github'), NM.sourceState({ name: 'github', state: 'ok', is_remote: true }).label]",
        {"data-sources": "local,github"},
        meta={},
    )
    assert out[0] == "github" and out[1] == "GI"
    assert 'aria-label="github"' in out[2]
    assert out[3] == "Healthy"


def test_a_broken_catalog_is_the_same_as_none() -> None:
    assert run_ds("NM.srcName('github')", meta={"source-catalog": "{not json"}) == "github"


def test_an_unknown_provider_from_a_registered_plugin_shows_its_catalog_title() -> None:
    catalog = json.loads(source_catalog_json())
    catalog["providers"].append(
        {
            "name": "fakeone",
            "title": "Fake One",
            "short_code": "FK",
            "hide_ref": False,
            "capabilities": [],
            "family": None,
        }
    )
    out = run_ds(
        "[NM.srcName('fakeone'), NM.srcCode('fakeone')]",
        meta={"source-catalog": json.dumps(catalog)},
    )
    assert out == ["Fake One", "FK"]


@pytest.mark.parametrize("state", json.loads(source_catalog_json())["states"])
def test_every_state_the_server_reports_has_its_own_words(state: str) -> None:
    words = run_ds(f"NM.sourceState({{ name: 'github', state: '{state}', is_remote: true }})")
    assert words["known"] is True
    assert (words["label"] == "Healthy") is (state == "ok")


def test_a_state_the_page_does_not_know_is_never_shown_as_healthy() -> None:
    catalog = json.loads(source_catalog_json())
    catalog["states"].append("paused")
    words = run_ds(
        "NM.sourceState({ name: 'github', state: 'paused', is_remote: true })",
        meta={"source-catalog": json.dumps(catalog)},
    )
    assert words["known"] is False
    assert words["label"] == "Paused" and words["shape"] == "waiting"


def test_the_local_source_in_good_order_reads_as_local() -> None:
    assert (
        run_ds("NM.sourceState({ name: 'local', state: 'ok', is_remote: false }).label") == "Local"
    )


@pytest.mark.parametrize(
    ("sources", "text"),
    [
        (
            [("github", "not_configured")],
            "",
        ),
        (
            [("github", "stale"), ("notion", "stale")],
            "GitHub and Notion data is old.",
        ),
        (
            [
                ("github", "not_configured"),
                ("todoist", "failing"),
                ("notion", "not_configured"),
                ("azure", "not_configured"),
            ],
            "Todoist stopped syncing.",
        ),
        (
            [("github", "never_synced"), ("notion", "never_synced")],
            "GitHub and Notion have not synced yet.",
        ),
    ],
)
def test_the_sources_banner_names_each_reason_once(
    sources: list[tuple[str, str]], text: str
) -> None:
    rows = json.dumps([{"name": n, "state": s, "is_remote": True} for n, s in sources])
    assert run_ds(f"NM.sourcesAttention({rows})") == text


def test_state_words_live_in_one_table() -> None:
    for name in ("item.js", "admin.js", "search.js", "ds.js"):
        text = (DS.parent / name).read_text(encoding="utf-8")
        assert '"Healthy"' not in text or name == "ds.js", name
        assert "SRC_WHY" not in text and "SRC_NOTE" not in text, name


def test_item_page_uses_the_shared_source_names() -> None:
    assert "SRC_TITLE" not in (DS.parent / "item.js").read_text(encoding="utf-8")


def test_no_script_reads_a_source_name_table_that_no_longer_exists() -> None:
    text = "".join(path.read_text(encoding="utf-8") for path in DS.parent.glob("*.js"))
    assert "SRC_NAMES" not in text and "SRC_TITLE" not in text and "SOURCE_NAMES" not in text
    assert "var HIDE_REF" not in text and "var SOURCES" not in text


SERVER_ZONE = (
    "(document.querySelector = function (s) { return s.indexOf('server-zone') >= 0 "
    "? { content: 'Pacific/Auckland' } : null; }, "
)


@pytest.fixture
def browser_in_los_angeles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "America/Los_Angeles")


def test_a_day_label_uses_the_servers_zone_not_the_browsers(browser_in_los_angeles: None) -> None:
    label = run_ds(SERVER_ZONE + "NM.day('2027-03-10T11:30:00Z'))")  # 00:30 on 11 Mar in Auckland
    assert label == "Thu 11 Mar"


def test_the_last_chart_day_is_today_in_the_servers_zone(browser_in_los_angeles: None) -> None:
    days = run_ds(SERVER_ZONE + "[NM.recentDays(14), NM.ymdIn('Pacific/Auckland', new Date())])")
    keys, today = days
    assert len(keys) == 14 and len(set(keys)) == 14 and keys == sorted(keys)
    assert keys[-1] == today


def test_snooze_choices_are_times_on_the_servers_clock(browser_in_los_angeles: None) -> None:
    out = run_ds(
        SERVER_ZONE
        + "NM.snoozeChoices(new Date('2026-12-01T00:00:00Z')).map(function (c) { return "
        "[c.label, new Intl.DateTimeFormat('en-GB', { timeZone: 'Pacific/Auckland', hour: '2-digit', "
        "minute: '2-digit', hour12: false }).format(c.until), NM.ymdIn('Pacific/Auckland', c.until)]; }))"
    )
    # 00:00Z is 13:00 on 1 Dec in Auckland: later today 17:00, tomorrow and next Monday at 08:30
    assert out == [
        ["Later today", "17:00", "2026-12-01"],
        ["Tomorrow", "08:30", "2026-12-02"],
        ["Next week", "08:30", "2026-12-07"],
    ]


_STREAM = (
    "(globalThis.__timers = [], globalThis.setInterval = function (f) { __timers.push(f); return 0; }, "
    "globalThis.EventSource = function () { globalThis.__es = this; this.addEventListener = function () {}; "
    "this.close = function () {}; }, "
    "globalThis.MutationObserver = function () { this.observe = function () {}; }, "
    "globalThis.fetch = function () { return new Promise(function () {}); }, "
    "listeners.DOMContentLoaded.forEach(function (f) { f(); }), "
)

_POLL = (
    "(function () { var n = 0, real = Date.now(), shift = 0; NM.live(function () { n += 1; }, 60000); "
    "Date.now = function () { return real + shift; }; "
    "for (var i = 0; i < 5; i++) { shift += 61000; __timers.forEach(function (f) { f(); }); } return n; })()"
)


def test_a_list_polls_every_minute_when_there_is_no_live_stream() -> None:
    assert run_ds(_STREAM + _POLL + ")") == 5


def test_a_list_polls_rarely_while_the_live_stream_is_connected() -> None:
    polls = run_ds(_STREAM + "(__es.onopen(), " + _POLL + "))")
    assert polls == 1


def test_polling_resumes_when_the_live_stream_drops() -> None:
    polls = run_ds(_STREAM + "(__es.onopen(), __es.onerror(), " + _POLL + "))")
    assert polls == 5


@pytest.mark.parametrize(
    ("stored", "release", "needs"),
    [("v2", "v2", False), ("v1", "v2", True), (None, "v2", True), ("v2", "", True)],
)
def test_the_whats_new_request_is_skipped_when_the_release_was_already_seen(
    stored: str | None, release: str, needs: bool
) -> None:
    value = "null" if stored is None else f"'{stored}'"
    assert (
        run_ds(
            f"NM.whatsNewNeedsFetch('{release}', {{ getItem: function () {{ return {value}; }} }})"
        )
        is needs
    )


def test_a_day_key_does_not_build_a_new_formatter_each_time() -> None:
    built = run_ds(
        "(function () { var n = 0, Real = Intl.DateTimeFormat; "
        "Intl.DateTimeFormat = function () { n += 1; return Real.apply(this, arguments); }; "
        "for (var i = 0; i < 50; i++) NM.ymdIn('UTC', new Date(i * 86400000)); "
        "Intl.DateTimeFormat = Real; return n; })()"
    )
    assert built <= 1


def _on_screen(row_ids: list[str]) -> str:
    rows = json.dumps(row_ids)
    return (
        "(NM.live.refreshers.push(function () {}), "
        f"document.querySelectorAll = function () {{ return {rows}.map(function (i) {{ return i; }}); }}, "
        f"document.querySelector = function (s) {{ return {rows}.some(function (i) {{ return s.indexOf('\"' + i + '\"') >= 0; }}) ? {{}} : null; }}, "
    )


@pytest.mark.parametrize(
    ("event", "counted"),
    [
        ("{ item_id: 'other', op: 'update_item' }", 0),
        ("{ item_id: 'a', op: 'update_item' }", 1),
        ("{ item_id: 'other', op: 'add_item' }", 1),
        ("{ item_id: 'other', op: 'bulk', count: 4 }", 4),
    ],
)
def test_a_change_to_an_item_that_is_not_on_screen_is_not_news(event: str, counted: int) -> None:
    out = run_ds(_on_screen(["a"]) + f"NM.onServerChange(undefined, {event}), NM.pendingChanges())")
    assert out == counted


def test_while_offline_only_the_added_nodes_are_scanned_for_write_controls() -> None:
    out = run_ds(
        "(function () { var callback = null, documentScans = 0, nodeScans = 0;"
        " globalThis.MutationObserver = function (cb) { callback = cb; this.observe = function () {}; this.disconnect = function () {}; };"
        " document.querySelectorAll = function () { documentScans += 1; return []; };"
        " NM.setWritesPaused(true);"
        " var afterPause = documentScans;"
        " var added = { nodeType: 1, matches: function () { return false; },"
        "   querySelectorAll: function () { nodeScans += 1; return []; } };"
        " for (var i = 0; i < 20; i++) callback([{ addedNodes: [added] }]);"
        " return { documentScans: documentScans - afterPause, nodeScans: nodeScans }; })()"
    )
    assert out == {"documentScans": 0, "nodeScans": 20}


def test_an_item_id_is_escaped_where_it_is_put_into_an_attribute() -> None:
    """A data field (``x.id``, ``x.url``, ``x.href``) never goes into an attribute raw, whatever
    the attribute or the text before it (``href="/projects/' + p.id``, ``id="mv-' + p.id``)."""
    import re

    pattern = re.compile(r"""=["'][^"'<>]*['"] \+ ((?:[A-Za-z_$]\w*\.)+(?:id|url|href)) \+ """)
    sites = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert sites == []


@pytest.mark.parametrize(
    ("n", "text"),
    [
        (0, "0 B"),
        (100, "100 B"),
        (1536, "2 KB"),
        (1048576, "1.0 MB"),
        (5 * 1048576, "5.0 MB"),
        (None, ""),
    ],
)
def test_one_formatter_writes_every_file_size(n: int | None, text: str) -> None:
    assert run_ds(f"NM.bytes({'null' if n is None else n})") == text


def test_no_page_formats_a_file_size_by_itself() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name != "ds.js"  # NM.bytes lives there
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "1048576" in line
    ]
    assert offenders == []


def test_the_clipboard_is_written_in_one_place() -> None:
    sites = [
        path.name
        for path in sorted(DS.parent.glob("*.js"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if "navigator.clipboard" in line
    ]
    assert sites == ["itemactions.js"], sites


@pytest.mark.parametrize(
    "markdown",
    [
        "```js\nlet a = 1;\n```\nAfter",
        "See [[Plan|the plan]] and [[Other]]",
        "- [ ] **bold** `code`\n# Title",
    ],
)
def test_there_is_one_markdown_stripper_for_previews(markdown: str) -> None:
    both = run_ds(
        f"[NM.plainText({json.dumps(markdown)}, 180), NM.plainPreview({json.dumps(markdown)}, 180)]"
    )
    assert both[0] == both[1]


def test_a_failed_load_says_what_failed_and_always_offers_retry() -> None:
    html = run_ds("NM.loadFailedHtml(new Error('<b>boom</b>'), 'tasks')")
    assert 'role="alert"' in html and "Could not load tasks:" in html
    assert "&lt;b&gt;boom&lt;/b&gt;" in html and "<b>boom</b>" not in html
    assert "data-load-retry" in html and 'id="retry"' not in html


def test_the_failed_load_block_is_not_hand_written_per_page() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name != "ds.js"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if 'id="retry"' in line or 'class="empty due-over" role="alert">Could not load' in line
    ]
    assert offenders == []


def test_a_failed_action_is_a_toast_not_a_line_on_the_page() -> None:
    out = run_ds(
        "(function () { var said = [], err = { textContent: '' };"
        " NM.toast = function (text) { said.push(text); };"
        " document.getElementById = function (id) { return id === 'err' ? err : null; };"
        " NM.showError(new Error('nope')); NM.showError('plain');"
        " return said.concat([err.textContent]); })()"
    )
    assert out == ["nope", "plain", ""]


# Forms keep a message beside them until the next try clears it; list pages use the toast.
FORM_ERRORS = {"settings.js", "connect.js", "item.js", "graph.js"}
FORM_PAGES = {"settingspage.html", "connectpage.html", "itempage.html", "graphpage.html"}


def test_only_form_pages_write_an_error_line() -> None:
    writers = {
        path.name
        for path in DS.parent.glob("*.js")
        if path.name != "ds.js" and '"err"' in path.read_text(encoding="utf-8")
    }
    assert writers <= FORM_ERRORS, writers - FORM_ERRORS
    pages = {
        path.name
        for path in (DS.parent.parent / "templates").glob("*.html")
        if 'id="err"' in path.read_text(encoding="utf-8")
    }
    assert pages <= FORM_PAGES, pages - FORM_PAGES


def test_local_date_keys_round_trip_through_one_pair_of_helpers() -> None:
    out = run_ds("[NM.ymd(new Date(2026, 0, 5)), NM.ymd(NM.fromYmd('2026-12-31'))]")
    assert out == ["2026-01-05", "2026-12-31"]


def test_only_ds_js_builds_a_date_key_by_hand() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name not in ("ds.js", "pickers.js")  # NM.ymd lives in pickers.js
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if 'String(d.getMonth() + 1).padStart(2, "0")' in line
    ]
    assert offenders == []


@pytest.mark.parametrize(
    ("created", "done", "text"),
    [
        ({"a": 5, "b": 2}, {"a": 3}, "7 created, 3 done"),
        ({"a": 2}, {"a": 4, "b": 1}, "2 created, 5 done"),
        ({}, {}, "0 created, 0 done"),
    ],
)
def test_the_created_versus_done_sentence_is_written_once(
    created: dict[str, int], done: dict[str, int], text: str
) -> None:
    out = run_ds(f"NM.flowSummary({json.dumps(created)}, {json.dumps(done)})")
    assert out["text"] == text and out["created"] + out["done"] == sum(created.values()) + sum(
        done.values()
    )


def test_no_page_words_the_created_versus_done_sentence_by_itself() -> None:
    offenders = [
        path.name
        for path in sorted(DS.parent.glob("*.js"))
        if "More is arriving" in path.read_text(encoding="utf-8")
        or ("More is coming in" in path.read_text(encoding="utf-8") and path.name != "ds.js")
    ]
    assert offenders == []


def test_a_page_registers_its_refresh_once_for_live_changes_and_nm_changed() -> None:
    out = run_ds(
        "(function () { var n = 0; var refresh = NM.page(function () { n += 1; });"
        " var before = NM.live.refreshers.length;"
        " (listeners['nm:changed'] || []).forEach(function (f) { f(); });"
        " return { refresh: typeof refresh, registered: before, ranOnChange: n }; })()"
    )
    assert out == {"refresh": "function", "registered": 1, "ranOnChange": 1}


def test_no_page_wires_its_own_live_refresh_and_nm_changed_listener() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name != "ds.js"  # NM.page lives there
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if 'addEventListener("nm:changed"' in line
    ]
    assert offenders == []


FLOW = json.loads(
    (Path(__file__).with_name("fixtures") / "flow_charts.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("width", [340, 700])
def test_the_daily_flow_chart_draws_exactly_what_it_drew_before_the_merge(width: int) -> None:
    out = run_ds(
        f"(function () {{ NM.recentDays = function () {{ return {json.dumps(FLOW['today_days'])}; }};"
        f" return NM.flowChartDays({json.dumps(FLOW['today_created'])}, {json.dumps(FLOW['today_done'])}, {width}); }})()"
    )
    assert out == FLOW["expected"][f"today_{width}"]


@pytest.mark.parametrize("days", [28, 90])
@pytest.mark.parametrize("width", [340, 700])
def test_the_weekly_flow_chart_draws_exactly_what_it_drew_before_the_merge(
    days: int, width: int
) -> None:
    out = run_ds(
        "(function () { NM.todayKey = function () { return '2026-11-30'; };"
        f" return NM.flowChartWeeks({json.dumps(FLOW['wk_created'])}, {json.dumps(FLOW['wk_done'])}, {days}, {width}); }})()"
    )
    assert out == FLOW["expected"][f"insights_{days}_{width}"]


def test_the_pages_no_longer_carry_their_own_flow_chart_drawing() -> None:
    for name in ("today.js", "insights.js"):
        text = (DS.parent / name).read_text(encoding="utf-8")
        assert "function chart(" not in text, name


_PAGE_BOOT = (
    "(function () { var host = { innerHTML: '', querySelector: function () { return host.block || null; } };"
    " var painted = []; var gates = [];"
    " function tick() { return new Promise(function (r) { setTimeout(r, 0); }); }"
    " function load() { return new Promise(function (resolve, reject) { gates.push({ resolve: resolve, reject: reject }); }); }"
)


def test_a_page_paints_only_the_newest_answer() -> None:
    out = run_ds(
        _PAGE_BOOT + " var page = NM.page({ host: function () { return host; }, load: load,"
        " render: function (d) { painted.push(d); } });"
        " page.load(); page.load();"
        " return tick().then(function () { gates[1].resolve('new'); return tick(); })"
        ".then(function () { gates[0].resolve('old'); return tick(); }).then(function () { return painted; }); })()"
    )
    assert out == ["new"]


def test_a_failed_load_fills_the_host_with_a_retry_that_loads_again() -> None:
    out = run_ds(
        _PAGE_BOOT
        + " var page = NM.page({ host: function () { return host; }, load: load, what: 'things',"
        " render: function (d) { painted.push(d); } });"
        " page.load();"
        " return tick().then(function () { gates[0].reject(new Error('down')); return tick(); }).then(function () {"
        "   var shown = host.innerHTML; page.load();"
        "   return tick().then(function () { gates[1].resolve('ok'); return tick(); })"
        "     .then(function () { return [shown, painted, gates.length]; }); }); })()"
    )
    shown, painted, loads = out
    assert "Could not load things: down" in shown and "data-load-retry" in shown
    assert painted == ["ok"] and loads == 2


def test_the_object_form_registers_one_refresh_for_live_changes() -> None:
    out = run_ds(
        "(function () { var n = 0; var host = { innerHTML: '' };"
        " var refresh = NM.page({ host: function () { return host; }, load: function () { n += 1; return Promise.resolve(n); },"
        " render: function () {} });"
        " var registered = NM.live.refreshers.length; refresh();"
        " return new Promise(function (r) { setTimeout(r, 0); }).then(function () { return [registered, n, typeof refresh.load]; }); })()"
    )
    assert out == [1, 1, "function"]


def test_a_page_can_react_to_a_failed_load_before_the_message_is_shown() -> None:
    out = run_ds(
        _PAGE_BOOT + " var seen = [];"
        " var page = NM.page({ host: function () { return host; }, load: load, render: function () {},"
        " onError: function (e) { seen.push(e.message + ':' + host.innerHTML.length); } });"
        " page.load();"
        " return tick().then(function () { gates[0].reject(new Error('down')); return tick(); })"
        ".then(function () { return seen; }); })()"
    )
    assert out == ["down:0"]


def test_a_page_can_show_its_own_error_instead_of_the_shared_block() -> None:
    out = run_ds(
        _PAGE_BOOT + " var shown = [];"
        " var page = NM.page({ host: function () { return host; }, load: load, render: function () {},"
        " failed: function (e, retry) { shown.push([e.message, typeof retry]); } });"
        " page.load();"
        " return tick().then(function () { gates[0].reject(new Error('down')); return tick(); })"
        ".then(function () { return [shown, host.innerHTML]; }); })()"
    )
    assert out == [[["down", "function"]], ""]


def test_an_automatic_refresh_can_be_held_back_but_an_explicit_load_never_is() -> None:
    out = run_ds(
        "(function () { var editing = true, n = 0; var host = { innerHTML: '' };"
        " var page = NM.page({ host: function () { return host; },"
        " load: function () { n += 1; return Promise.resolve(n); }, render: function () {},"
        " when: function () { return !editing; } });"
        " page(); page();"
        " return new Promise(function (r) { setTimeout(r, 0); }).then(function () {"
        "   var heldBack = n; page.load(); editing = false; page();"
        "   return new Promise(function (r) { setTimeout(r, 0); }).then(function () { return [heldBack, n]; }); }); })()"
    )
    assert out == [0, 2]


def test_every_list_page_uses_the_full_page_wrapper() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        if path.name not in shared_client.NAMES
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "NM.page(" in line and "NM.page({" not in line
    ]
    assert offenders == []


def test_nav_counts_is_asked_once_while_a_request_is_in_flight() -> None:
    out = run_ds(
        "(function () { var calls = 0, finish;"
        " NM.api = function () { calls += 1; return new Promise(function (resolve) { finish = resolve; }); };"
        " var a = NM.navCounts(), b = NM.navCounts(); var sameWhileWaiting = a === b, during = calls;"
        " finish({ n: 1 });"
        " return a.then(function () { return new Promise(function (r) { setTimeout(r, 0); }); }).then(function () {"
        "   NM.navCounts({ fresh: true }); return [sameWhileWaiting, during, calls]; }); })()"
    )
    assert out == [True, 1, 2]


def test_a_page_reader_after_the_answer_reuses_it_and_a_refresh_asks_again() -> None:
    # A page whose own data arrives after the sidebar's counts must not ask a second time.
    out = run_ds(
        "(function () { var calls = 0;"
        " NM.api = function () { calls += 1; return Promise.resolve({ n: calls }); };"
        " return NM.navCounts().then(function () { return new Promise(function (r) { setTimeout(r, 0); }); })"
        " .then(function () { return NM.navCounts(); }).then(function (late) {"
        "   var afterLate = calls;"
        "   return NM.navCounts({ fresh: true }).then(function (fresh) {"
        "     return [late.n, afterLate, fresh.n, calls]; }); }); })()"
    )
    assert out == [1, 1, 2, 2]


def test_no_page_script_asks_for_nav_counts_by_itself() -> None:
    offenders = [
        f"{path.name}:{number}"
        for path in sorted(DS.parent.glob("*.js"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if "NM.server.nav.counts()" in line
    ]
    assert len(offenders) == 1 and offenders[0].startswith("ds.js:"), (
        offenders
    )  # NM.navCounts itself


_PAGES_BOOT = (
    "(function () { var pending = 0, peak = 0, urls = [];"
    " NM.api = function (u) { urls.push(u); pending += 1; peak = Math.max(peak, pending);"
    "   return new Promise(function (r) { setTimeout(function () { pending -= 1; var o = +u.split('=c')[1];"
    "     r({ items: [o, o + 1], next_cursor: o + 2 < 8 ? 'c' + (o + 2) : null, total: 8 }); }, 5); }); };"
    " function urlFor(c) { return NM.api('/p?cursor=' + c); }"
)


def test_each_page_of_a_refresh_follows_the_cursor_of_the_one_before() -> None:
    out = run_ds(
        _PAGES_BOOT
        + " return NM.readPages(8, { items: [0, 1], next_cursor: 'c2', total: 8 }, urlFor)"
        ".then(function (d) { return { peak: peak, urls: urls, items: d.items, next: d.next_cursor, total: d.total }; }); })()"
    )
    assert out["peak"] == 1 and out["urls"] == ["/p?cursor=c2", "/p?cursor=c4", "/p?cursor=c6"]
    assert out["items"] == [0, 1, 2, 3, 4, 5, 6, 7] and out["next"] is None and out["total"] == 8


def test_a_refresh_reads_no_more_pages_than_were_loaded() -> None:
    out = run_ds(
        _PAGES_BOOT
        + " return NM.readPages(4, { items: [0, 1], next_cursor: 'c2', total: 8 }, urlFor)"
        ".then(function (d) { return { urls: urls, items: d.items.length, next: d.next_cursor }; }); })()"
    )
    assert out == {"urls": ["/p?cursor=c2"], "items": 4, "next": "c4"}


@pytest.mark.parametrize(
    "first",
    [
        "{ items: [0, 1, 2, 3], next_cursor: null, total: 4 }",
        "{ items: [0, 1], next_cursor: 'c2', total: 8 }",
    ],
)
def test_nothing_more_is_read_when_the_first_page_is_enough(first: str) -> None:
    want = 4 if "null" in first else 2
    out = run_ds(
        _PAGES_BOOT
        + f" return NM.readPages({want}, {first}, urlFor).then(function () {{ return urls; }}); }})()"
    )
    assert out == []


# --- per-item abilities (`can`) ------------------------------------------------------------------


def test_an_items_own_flags_win_over_its_providers() -> None:
    out = run_ds(
        "[NM.can({ source: 'github', can: { due: false } }, 'due'), NM.can({ source: 'github' }, 'due'), NM.can({ source: 'github' }, 'body'), NM.can({ source: 'local' }, 'body')]"
    )
    assert out == [False, True, False, True]


def test_without_the_catalog_a_control_is_offered_and_the_server_decides() -> None:
    assert run_ds("NM.can({ source: 'github' }, 'due')", meta={}) is True


def _palette(can: dict[str, bool], is_task: bool = True) -> list[str]:
    view = {"item": {"is_task": is_task, "done": False, "pinned": False}, "source": "x", "can": can}
    return run_ds(
        f"NM.paletteActions.available({{ ids: ['a'], page: 'item' }}, {json.dumps(view)}).map(function (a) {{ return a[0]; }})",
        extra=("paletteactions.js",),
    )


def test_the_palette_offers_only_what_the_item_can_do() -> None:
    nothing = dict.fromkeys(json.loads(source_catalog_json())["providers"][0]["can"], False)
    assert _palette(nothing) == ["parent", "blocker", "pin", "link"]
    everything = dict.fromkeys(nothing, True)
    assert _palette(everything) == [
        "done",
        "snooze",
        "move",
        "parent",
        "blocker",
        "due",
        "assign",
        "tag",
        "pin",
        "archive",
        "link",
    ]


def test_the_palette_and_the_item_page_read_the_same_flags() -> None:
    item = (DS.parent / "item.js").read_text(encoding="utf-8")
    palette = (DS.parent / "paletteactions.js").read_text(encoding="utf-8")
    for text in (item, palette):
        assert 'source === "local"' not in text and 'source !== "local"' not in text
    for flag in ("due", "assignee", "tags", "move", "snooze", "archive", "done", "undone"):
        assert f"can.{flag}" in item or f'"{flag}")' in item, flag


def test_no_page_decides_an_ability_by_a_source_name() -> None:
    pages = ("item.js", "upcoming.js", "notes.js", "archive.js", "pickers.js", "paletteactions.js")
    for path in (DS.parent / name for name in pages):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"source\s*[!=]==?\s*\"(?!all\")\w+\"", text), path.name


_STREAM_WITH_HANDLERS = _STREAM.replace(
    "this.addEventListener = function () {};",
    "this.h = {}; this.addEventListener = function (t, f) { this.h[t] = f; };",
)


@pytest.mark.parametrize(("reconnected", "expected"), [(True, 1), (False, 2)])
def test_events_replayed_after_a_reconnect_are_not_counted_again(
    reconnected: bool, expected: int
) -> None:
    drop = "__es.onerror(), __es.onopen(), " if reconnected else ""
    script = (
        _STREAM_WITH_HANDLERS
        + "NM.live.refreshers.push(function () {}), __es.onopen(), "
        + drop
        + "__es.h.connected({data: '{\"seq\": 5}'}), "
        + '__es.h.item_changed({data: \'{"type": "item_changed", "seq": 4}\'}), '
        + '__es.h.item_changed({data: \'{"type": "item_changed", "seq": 6}\'}), '
        + "NM.pendingChanges())"
    )
    assert run_ds(script) == expected


@pytest.mark.parametrize(
    ("url", "markup"),
    [
        ("/api/v1/attachments/a1/file", "/api/v1/attachments/a1/file"),
        ("https://example.com/a?b=1&c=2", "https://example.com/a?b=1&amp;c=2"),
        ("javascript:alert(1)", "#"),
        ("//evil.example/x", "#"),
        ('/x"onerror="y', "/x&quot;onerror=&quot;y"),
        ('/x" onerror="y', "#"),
        (None, "#"),
    ],
)
def test_href_keeps_local_paths_and_web_links_and_escapes_them(
    url: str | None, markup: str
) -> None:
    assert run_ds(f"NM.href({json.dumps(url)})") == markup


def test_a_credential_save_lists_its_warnings_then_its_env_overrides() -> None:
    saved = {
        "warnings": ["Accepted, but the Status column is missing."],
        "env_overrides": [{"field": "token", "env_var": "NOTESMCP_GITHUB_TOKEN"}],
    }
    assert run_ds(f"NM.saveNotes({json.dumps(saved)})") == [
        "Accepted, but the Status column is missing.",
        "token comes from NOTESMCP_GITHUB_TOKEN, which wins over the value saved here.",
    ]
    assert run_ds("NM.saveNotes({ warnings: [], env_overrides: [] })") == []


def test_both_credential_forms_show_what_the_save_reported() -> None:
    for name in ("settings.js", "connect.js"):
        assert "NM.saveNotes(" in (DS.parent / name).read_text(encoding="utf-8"), name


@pytest.mark.parametrize(
    ("results", "name", "text"),
    [
        (
            {
                "a": {"outcome": "ok"},
                "b": {"outcome": "failed"},
                "c": {"outcome": "not_configured"},
            },
            None,
            "1 synced, 1 failed",
        ),
        ({}, None, "Nothing to sync: no source is connected"),
        (
            {"github": {"outcome": "not_configured"}},
            None,
            "Nothing to sync: no source is connected",
        ),
        (
            {"github": {"outcome": "running"}, "todoist": {"outcome": "running"}},
            None,
            "Sync running in the background",
        ),
        ({"a": {"outcome": "ok", "items_upserted": 1}}, "a", "Synced 1 item"),
        ({"a": {"outcome": "failed", "error": "boom"}}, "a", "Sync failed: boom"),
    ],
)
def test_a_sync_is_summed_up_by_what_happened(results: dict, name: str | None, text: str) -> None:
    """The palette once said "Synced 3 sources" when one had failed (UI-010)."""
    expr = f"NM.syncSummary({json.dumps(results)}, {json.dumps(name)})"
    assert run_ds(expr, extra=("palette.js",)) == text


def test_every_sync_toast_goes_through_the_one_summary() -> None:
    for name in ("palette.js", "admin.js"):
        text = (DS.parent / name).read_text(encoding="utf-8")
        assert "NM.toast(NM.syncSummary(" in text, name
        assert 'Sync running in the background"); return' not in text, name


@pytest.mark.parametrize(
    ("secs", "bare", "text"),
    [
        (30, False, "just now"),
        (600, True, "10 min"),
        (600, False, "10 min ago"),
        (7200, False, "2 h ago"),
        (172800, False, "2 d ago"),
    ],
)
def test_a_sync_age_reads_in_the_largest_unit(secs: int, bare: bool, text: str) -> None:
    """A two-day-old sync used to read "2880 min ago" on the Sources page (UI-010)."""
    assert run_ds(f"NM.agoSecs({secs}, {json.dumps(bare)})") == text


def test_no_page_counts_minutes_or_overdue_days_by_hand() -> None:
    for path in sorted(DS.parent.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        assert "last_sync_age_secs / 60" not in text, path.name
        assert '" day" + (t.days_overdue' not in text, path.name


def test_every_popover_shares_one_dismissal() -> None:
    """Snooze and the date picker each carried their own outside-click and Escape code (UI-010)."""
    pickers = (DS.parent / "pickers.js").read_text(encoding="utf-8")
    assert pickers.count('addEventListener("mousedown", away, true)') == 1
    # NM.menu (every menu, snooze and the row "⋯" menu included) and the date picker.
    assert pickers.count("NM.popover(") == 2
    # The filter popover lives with the table controls and goes through NM.popover too.
    tables = (DS.parent / "tables.js").read_text(encoding="utf-8")
    assert "mousedown" not in tables and tables.count("NM.popover(") == 1


def test_a_credential_save_names_the_values_it_removed() -> None:
    assert run_ds('NM.saveNotes({ warnings: [], env_overrides: [], cleared: ["base_url"] })') == [
        "Removed: base_url."
    ]


def test_settings_offers_remove_for_a_saved_optional_value_and_sends_clear() -> None:
    form = (DS.parent / "sourceactions.js").read_text(encoding="utf-8")
    assert '!f.required && f.state === "saved"' in form and "data-clear=" in form
    js = (DS.parent / "settings.js").read_text(encoding="utf-8")
    assert "NM.sourceForm.fieldsHtml(s)" in js and "sent.missing" in js
    assert "S.connectSource(name, sent.values, sent.clear)" in js
    api = (DS.parent / "api.js").read_text(encoding="utf-8")
    assert "{ values: values, clear: clear }" in api


def test_titles_read_as_plain_text_as_on_the_phone() -> None:
    # The same cases drive Android's PlainTitleTest, so the two surfaces cannot drift apart.
    fixture = DS.parents[4] / "android" / "fixtures" / "plain_titles.json"
    cases = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
    raws = json.dumps([c["raw"] for c in cases])
    got = run_ds(f"{raws}.map(function (t) {{ return NM.plainTitle(t); }})")
    assert got == [c["plain"] for c in cases]


def test_linkify_links_the_same_addresses_as_the_android_app() -> None:
    fixture = DS.parents[4] / "android" / "fixtures" / "linkify_cases.json"
    cases = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
    texts = json.dumps([c["text"] for c in cases])
    got = run_ds(f"{texts}.map(function (t) {{ return NM.linkify(t); }})")
    hrefs = [[html.unescape(h) for h in re.findall(r'href="([^"]*)"', out)] for out in got]
    assert hrefs == [c["links"] for c in cases]


SNOOZE_CASES = json.loads(
    (DS.parents[4] / "android" / "fixtures" / "snooze_choices.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize(
    "case", SNOOZE_CASES, ids=[f"{c['zone']}@{c['now']}" for c in SNOOZE_CASES]
)
def test_snooze_choices_match_the_phone(case: dict[str, Any]) -> None:
    # The same cases drive Android's SnoozeChoicesTest.
    got = run_ds(
        f"NM.snoozeChoices(new Date({json.dumps(case['now'])}))"
        ".map(function (c) { return { label: c.label, until: c.until.toISOString() }; })",
        meta={"source-catalog": source_catalog_json(), "server-zone": case["zone"]},
        extra=("pickers.js",),
    )
    assert got == [{"label": c["label"], "until": c["until"]} for c in case["choices"]]


TABLES = ("tables.js",)


def test_a_table_state_survives_the_url_round_trip() -> None:
    state = {
        "sort": {"field": "amount", "dir": "desc"},
        "filters": [
            {"field": "stage", "op": "eq", "value": "Won: big"},
            {"field": "amount", "op": "gt", "value": "10000"},
        ],
        "cols": ["name", "amount"],
        "q": "acme & co",
    }
    expression = (
        "(function () { var s = " + json.dumps(state) + "; var url = NM.tableState.write(s);"
        " return [url, NM.tableState.read(url, ['name', 'amount', 'stage'])]; })()"
    )
    out = run_ds(expression, extra=TABLES)
    url, back = out
    assert url.startswith("?sort=amount%3Adesc&f=stage%3Aeq%3AWon%3A+big&f=amount%3Agt%3A10000")
    assert back == {**state, "dropped": 0, "layout": "table", "by": None}


def test_a_board_layout_and_its_field_ride_in_the_url_and_a_saved_view() -> None:
    expression = (
        "(function () { var s = {sort: null, filters: [], cols: null, q: '', layout: 'board', by: 'stage'};"
        " var url = NM.tableState.write(s); var view = NM.tableState.toView(s);"
        " return [url, NM.tableState.read(url, ['stage']), view, NM.tableState.fromView(view),"
        " NM.tableState.read('?layout=board&by=gone', ['stage'])]; })()"
    )
    url, back, view, again, gone = run_ds(expression, extra=TABLES)
    assert url == "?layout=board&by=stage"
    assert (back["layout"], back["by"], back["dropped"]) == ("board", "stage", 0)
    assert view == {"layout": "board", "group": "stage"}
    assert (again["layout"], again["by"]) == ("board", "stage")
    assert (gone["layout"], gone["by"], gone["dropped"]) == ("board", None, 1)


def test_a_table_state_drops_what_the_type_no_longer_has() -> None:
    back = run_ds(
        "NM.tableState.read('?sort=gone:asc&f=gone:eq:x&f=stage:like:x&f=stage:eq:new&cols=gone,name&q=', ['name', 'stage'])",
        extra=TABLES,
    )
    assert back == {
        "sort": None,
        "filters": [{"field": "stage", "op": "eq", "value": "new"}],
        "cols": ["name"],
        "q": "",
        "dropped": 4,
        "layout": "table",
        "by": None,
    }


def test_an_empty_table_state_writes_nothing() -> None:
    assert (
        run_ds("NM.tableState.write({sort: null, filters: [], cols: null, q: ''})", extra=TABLES)
        == ""
    )


def test_a_list_remembers_its_rows_and_a_page_opened_from_it_steps_through_them() -> None:
    out = run_ds(
        "(function () {"
        " NM.listContext.remember(['a', 'b', 'c'], 5);"
        " document.referrer = 'http://127.0.0.1:8765/notes?x=1';"
        " var first = NM.listContext.around('a'), mid = NM.listContext.around('b');"
        " document.referrer = 'http://127.0.0.1:8765/item/b';"
        " var stepped = NM.listContext.around('c');"
        " return [first, mid, stepped, NM.listContext.around('zz')];"
        "})()"
    )
    first, mid, stepped, missing = out
    assert first == {
        "prev": None,
        "next": "b",
        "more": False,
        "index": 1,
        "total": 5,
        "listUrl": "/notes?x=1",
    }
    assert (mid["prev"], mid["next"], mid["index"]) == ("a", "c", 2)
    assert (stepped["prev"], stepped["next"], stepped["index"]) == ("b", None, 3)
    assert missing is None


def test_a_page_reached_another_way_draws_no_list() -> None:
    out = run_ds(
        "(function () {"
        " NM.listContext.remember(['a', 'b']);"
        " document.referrer = 'http://127.0.0.1:8765/search?q=x';"
        " var elsewhere = NM.listContext.around('a');"
        " document.referrer = '';"
        " var typed = NM.listContext.around('a');"
        " document.referrer = 'http://127.0.0.1:8765/item/zz';"
        " return [elsewhere, typed, NM.listContext.around('a')];"
        "})()"
    )
    assert out == [None, None, None]


def test_past_the_last_row_the_next_page_is_read_and_kept() -> None:
    out = run_ds(
        "(function () {"
        " var asked = [];"
        " NM.server.records.find = function (body) { asked.push(body); return Promise.resolve("
        "   {items: [{id: 'b'}, {id: 'c'}], next_cursor: null, total: 3}); };"
        " NM.listContext.remember(['a', 'b'], 3, {call: 'records.find', arg: {type_name: 'Deal', cursor: null}, cursor: 'K2'});"
        " document.referrer = 'http://127.0.0.1:8765/notes';"
        " var before = NM.listContext.around('b');"
        " return NM.listContext.loadMore().then(function (added) {"
        "   return [before.more, before.next, added, asked, NM.listContext.around('b'), NM.listContext.around('c')]; });"
        "})()"
    )
    more, nxt, added, asked, after, last = out
    assert (more, nxt, added) == (True, None, True)
    assert asked == [{"type_name": "Deal", "cursor": "K2"}]
    assert (after["next"], after["more"], after["total"]) == ("c", False, 3)
    assert (last["index"], last["next"], last["more"]) == (3, None, False)


def test_without_storage_a_list_is_simply_not_remembered() -> None:
    out = run_ds(
        "(function () {"
        " sessionStorage.setItem = function () { throw new Error('quota'); };"
        " NM.listContext.remember(['a']);"
        " document.referrer = 'http://127.0.0.1:8765/notes';"
        " return NM.listContext.around('a');"
        "})()"
    )
    assert out is None


def test_a_list_keeps_at_most_two_thousand_rows_and_then_reads_no_further() -> None:
    out = run_ds(
        "(function () {"
        " var ids = []; for (var i = 0; i < 2100; i++) ids.push('r' + i);"
        " NM.listContext.remember(ids, 5000, {call: 'records.find', arg: {}, cursor: 'K'});"
        " document.referrer = 'http://127.0.0.1:8765/notes';"
        " var last = NM.listContext.around('r1999');"
        " return [last.index, last.next, last.more, NM.listContext.around('r2000')];"
        "})()"
    )
    assert out == [2000, None, False, None]


@pytest.mark.parametrize(
    ("op", "verb"),
    [
        ("sync_create", "created"),
        ("sync_update", "changed"),
        ("sync_complete", "completed"),
        ("sync_reopen", "reopened"),
        ("sync_delete", "deleted"),
    ],
)
def test_a_change_a_sync_brought_in_reads_as_what_the_tool_did(op: str, verb: str) -> None:
    assert run_ds(f"NM.verb({json.dumps(op)})") == verb


@pytest.mark.parametrize(
    ("status", "shape"),
    [("overdue", "st-open"), ("open", "st-open"), ("waiting", "st-waiting"), (None, "st-open")],
)
def test_a_complete_button_draws_a_circle_never_the_overdue_warning(
    status: str | None, shape: str
) -> None:
    assert f'class="st {shape}"' in run_ds(f"NM.completeGlyph({json.dumps(status)})")


@pytest.mark.parametrize(
    ("text", "html"),
    [
        (
            "See https://example.com/a?b=1.",
            'See <a class="link" href="https://example.com/a?b=1" target="_blank" rel="noopener noreferrer">https://example.com/a?b=1</a>.',
        ),
        (
            "(http://x.test)",
            '(<a class="link" href="http://x.test" target="_blank" rel="noopener noreferrer">http://x.test</a>)',
        ),
        ("<b>no</b> javascript:alert(1)", "&lt;b&gt;no&lt;/b&gt; javascript:alert(1)"),
        (None, ""),
    ],
)
def test_linkify_makes_web_addresses_links_and_escapes_the_rest(
    text: str | None, html: str
) -> None:
    assert run_ds(f"NM.linkify({json.dumps(text)})") == html


@pytest.mark.parametrize(
    ("body", "kept"),
    [
        ("@Ann please look", True),
        ("thanks @ann.", True),
        ("(@Ann) and [@Ann]", True),
        ("@Anna please look", False),  # picked Ann, then typed Anna: Ann is not tagged
        ("mail ann@Ann.example.com", False),
        ("@Ann_2 here", False),
        ("@Anné here", False),
        ("no tag at all", False),
    ],
)
def test_a_picked_agent_stays_tagged_only_while_its_whole_tag_is_there(
    body: str, kept: bool
) -> None:
    # The same boundaries as the server's parse_mentions, so a picked id never rides along on a
    # longer name the person typed over it.
    expression = f"NM.agentChats.hasTag({json.dumps(body)}, '@Ann')"
    assert run_ds(expression, extra=("agentchatwords.js", "agentchats.js")) is kept


_HELPER_STEPS = [
    {"id": "s1", "label": "Read CLAUDE.md", "outcome": "done"},
    {"id": "h1", "label": "Helper: Web pages", "outcome": "running", "kind": "helper"},
    {"id": "c1", "label": "Read login.html", "outcome": "done", "parent": "h1"},
    {"id": "c2", "label": "Ran npm test", "outcome": "running", "parent": "h1"},
    {"id": "h2", "label": "Helper: Android", "outcome": "stopped", "kind": "helper"},
]


def test_a_helpers_own_steps_fold_under_it_and_say_what_it_is_doing() -> None:
    html = run_ds(
        f"NM.agentChatWords.stepsHtml({json.dumps(_HELPER_STEPS)}, {{h1: true}})",
        extra=("agentchatwords.js",),
    )
    # The agent's own step, then each helper with its own steps inside it, not beside it.
    assert (
        html.index("Read CLAUDE.md")
        < html.index("Helper: Web pages")
        < html.index("Read login.html")
    )
    assert html.count('class="ac-step ') == 5
    assert '<details class="ac-helper-steps" data-ac-helper="h1" open>' in html
    assert "2 steps" in html
    # A running helper says what it is doing now; a stopped one reads stopped.
    assert '<span class="meta">· Ran npm test</span>' in html
    assert "ac-step-stopped" in html and "(stopped)" in html


def test_the_steps_line_counts_helpers_still_working() -> None:
    progress = {
        "order": [s["id"] for s in _HELPER_STEPS],
        "steps": {s["id"]: s for s in _HELPER_STEPS},
    }
    line = run_ds(
        f"NM.agentChatWords.stepsLine({json.dumps(progress)})", extra=("agentchatwords.js",)
    )
    assert line == "5 steps, 1 helper working"


def test_cpu_and_memory_read_as_android_words_them() -> None:
    mb = 1024 * 1024
    words = run_ds(
        f"[NM.agentChatWords.usageText({{cpu_percent: 12.4, memory_bytes: {210 * mb}}}),"
        f" NM.agentChatWords.usageText({{cpu_percent: 180.6, memory_bytes: {1536 * mb}}}),"
        " NM.agentChatWords.usageText({cpu_percent: 0, memory_bytes: 1000}),"
        " NM.agentChatWords.usageText(null)]",
        extra=("agentchatwords.js",),
    )
    # Several busy cores read above 100%; memory is never "0 MB".
    assert words == ["CPU 12% · 210 MB", "CPU 181% · 1.5 GB", "CPU 0% · 1 MB", ""]


def test_an_agents_conversations_are_counted_in_words() -> None:
    lines = run_ds(
        "[NM.agentChatWords.conversationsLine(1, 0), NM.agentChatWords.conversationsLine(3, 1)]",
        extra=("agentchatwords.js",),
    )
    assert lines == ["1 conversation", "3 conversations · 1 running"]


def test_a_calendar_day_reads_as_words() -> None:
    days = run_ds(
        "[NM.todayKey(), NM.addDays(NM.todayKey(), 1), NM.addDays(NM.todayKey(), -1),"
        " NM.dayOfKey('2031-03-14')].map(function (k, i) { return i < 3 ? NM.dayOfKey(k) : k; })"
    )
    assert days == ["Today", "Tomorrow", "Yesterday", "Fri 14 Mar"]


DUE_ON_DAY_CASES = json.loads(
    (DS.parents[4] / "android" / "fixtures" / "due_on_day.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize("case", DUE_ON_DAY_CASES, ids=[c["why"] for c in DUE_ON_DAY_CASES])
def test_a_day_picked_for_an_item_keeps_its_time_as_on_the_phone(
    browser_in_los_angeles: None, case: dict[str, Any]
) -> None:
    # The same cases drive Android's PickDate test. Upcoming sent 12:00 and the item page midnight.
    sent = run_ds(
        f"NM.dueOnDay({json.dumps(case['day'])}, {json.dumps(case['due_at'])})",
        meta={"source-catalog": source_catalog_json(), "server-zone": case["zone"]},
    )
    assert sent == case["wall"] + ":00"


def test_upcoming_and_the_item_page_move_a_due_with_the_shared_rule() -> None:
    upcoming = (DS.parent / "upcoming.js").read_text(encoding="utf-8")
    item = (DS.parent / "item.js").read_text(encoding="utf-8")
    assert '"12:00"' not in upcoming and "NM.dueOnDay(NM.ymd(day), before)" in upcoming
    assert "NM.dueOnDay(c.date, v.item.due_at)" in item


_ANNOUNCE = (
    "(function () { var status = { textContent: '' }; var heard = [];"
    " document.getElementById = function (id) { return id === 'sr-status' ? status : null; };"
    " function wait() { return new Promise(function (r) { setTimeout(function () { heard.push(status.textContent);"
    " r(); }, 450); }); }"
)


def test_the_status_line_says_only_the_last_of_a_burst_and_never_repeats() -> None:
    heard = run_ds(
        _ANNOUNCE + " NM.announce('D'); NM.announce('Due Fri'); NM.announce('Due Fri, Tag x');"
        " return wait().then(function () { status.textContent = 'cleared'; NM.announce('Due Fri, Tag  x');"
        " return wait(); }).then(function () { return heard; }); })()"
    )
    # Typing "D", "Due Fri", ... says only the last; the same words again are not said twice.
    assert heard == ["Due Fri, Tag x", "cleared"]


def test_the_count_line_gives_way_to_a_fuller_line_from_the_same_render() -> None:
    heard = run_ds(
        _ANNOUNCE + " NM.announce('March 2027. 4 tasks'); NM.announce('4 tasks', true);"
        " return wait().then(function () { NM.announce('5 tasks', true); return wait(); })"
        ".then(function () { return heard; }); })()"
    )
    assert heard == ["March 2027. 4 tasks", "5 tasks"]


def _posts(*ids: str) -> str:
    return "[" + ",".join(f"{{id:'{i}'}}" for i in ids) + "]"


@pytest.mark.parametrize(
    ("before", "fresh", "kept"),
    [
        # Two earlier pages read back, one new post: the earlier ones stay above the fresh page.
        (_posts("a", "b", "c", "d"), _posts("c", "d", "e"), ["a", "b", "c", "d", "e"]),
        # More arrived than a page: the fresh page no longer reaches what was shown, so it stands alone.
        (_posts("a", "b"), _posts("x", "y"), ["x", "y"]),
        # Nothing was read back: the fresh page as it is.
        (_posts("c", "d"), _posts("c", "d", "e"), ["c", "d", "e"]),
    ],
    ids=["keeps-earlier", "gap", "nothing-earlier"],
)
def test_a_chat_refresh_keeps_the_messages_read_back(
    before: str, fresh: str, kept: list[str]
) -> None:
    out = run_ds(
        f"(function () {{ var v = NM.agentChatWords.keepEarlier({{posts: {before}, next_cursor: 'old'}},"
        f" {{posts: {fresh}, next_cursor: 'new', chat: {{id: 'c1'}}}});"
        " return [v.posts.map(function (p) { return p.id; }), v.next_cursor, v.chat.id]; })()",
        extra=("agentchatwords.js",),
    )
    cursor = "old" if kept[0] == "a" else "new"
    assert out == [kept, cursor, "c1"]


def test_a_chat_refresh_keeps_opened_step_lists() -> None:
    js = (DS.parent / "agentchats.js").read_text(encoding="utf-8")
    assert "view = NM.agentChatWords.keepEarlier(before, v);" in js
    assert 'querySelectorAll("[data-ac-steps][open]")' in js


def test_changed_lines_show_only_the_lines_one_side_holds() -> None:
    out = run_ds(
        'NM.changedLines("# Plan\\n\\nOld words\\n- Redis", "# Plan\\n\\nNew words\\n- Redis\\na\\nb\\nc")',
        extra=("liststeps.js",),
    )
    assert out == {
        "removed": {"lines": ["Old words"], "more": 0},
        "added": {"lines": ["New words", "a", "b"], "more": 1},
    }


def test_a_preview_names_the_site_not_the_whole_address() -> None:
    text = "See https://www.tracker.example.com/T-1?x=2 and <http://a.test/b>. [Plan](https://c.test/d)"
    assert (
        run_ds(f"NM.plainPreview({json.dumps(text)})") == "See tracker.example.com and a.test. Plan"
    )


def test_a_date_key_reads_as_its_own_day_in_a_zone_west_of_utc() -> None:
    """A burn-up point's date key was read as a UTC instant and shown in the server zone, so a
    server west of UTC labelled every week a day early (code review of phase 2)."""
    west = {"source-catalog": source_catalog_json(), "server-zone": "America/New_York"}
    old = run_ds(
        'new Date("2026-12-25").toLocaleDateString("en-GB", '
        '{ day: "numeric", month: "short", timeZone: NM.zoneId() })',
        meta=west,
    )
    assert old == "24 Dec"  # the bug, shown for what it was
    assert run_ds('NM.shortDayOfKey("2026-12-25")', meta=west, extra=("pickers.js",)) == "25 Dec"
    project = (DS.parent / "project.js").read_text(encoding="utf-8")
    assert "NM.shortDayOfKey(p.at)" in project and "new Date(p.at)" not in project
