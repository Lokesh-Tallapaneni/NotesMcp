"""Static guards for the dashboard scripts, styles and templates."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.web import shared_client

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
STATIC = WEB / "static"
SCRIPTS = sorted(STATIC.glob("*.js"))
OWN_SCRIPTS = [p for p in SCRIPTS if "min" not in p.name]


def _text(path: Path) -> str:
    if path.name == "ds.js":
        return shared_client.text()
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("script", OWN_SCRIPTS, ids=lambda p: p.name)
def test_an_item_link_never_puts_a_raw_id_in_the_address(script: Path) -> None:
    raw = re.findall(
        r"""href="/item/' \+ (?!encodeURIComponent)([A-Za-z_][\w.\[\]]*) \+""", _text(script)
    )
    assert raw == [], f"{script.name} builds an item link from an unescaped value: {raw}"


def test_item_links_are_still_built_somewhere() -> None:
    assert sum(_text(p).count("encodeURIComponent(") for p in OWN_SCRIPTS) > 20


def test_a_failed_request_gets_a_plain_sentence_not_a_parser_error() -> None:
    ds = _text(STATIC / "ds.js")
    assert "NM.errorText = function" in ds
    assert "JSON.parse(t)" in ds and "catch (_)" in ds, (
        "a non-JSON answer must not throw a SyntaxError"
    )
    for sentence in ("Too many requests", "The server had a problem", "not allowed to do that"):
        assert sentence in ds


def test_days_overdue_has_a_singular() -> None:
    ds = _text(STATIC / "ds.js")
    assert "NM.overdueLabel" in ds and '"1 day overdue"' in ds
    assert 'days_overdue + " days overdue' not in ds


def test_new_item_buttons_drawn_after_load_still_work() -> None:
    ds = _text(STATIC / "ds.js")
    assert 'document.querySelectorAll("[data-new-item]")' not in ds
    assert 'e.target.closest("[data-new-item]")' in ds


def test_the_new_item_dialog_creates_in_one_call_through_the_shared_session() -> None:
    ds = _text(STATIC / "ds.js")
    dialog = ds[ds.index("function wireNewItem") : ds.index("function wirePalette")]
    assert "NM.quickAdd.session()" in dialog and "qa.submit(" in dialog
    assert 'method: "PATCH"' not in dialog and "/priority" not in dialog, "no follow-up calls"
    assert "createdItem" not in ds and "createKey" not in ds, "the pipeline lives in quickadd.js"


def test_the_palette_tells_a_screen_reader_which_option_is_active() -> None:
    ds = _text(STATIC / "ds.js")
    assert "pal-opt-" in ds
    assert "aria-activedescendant" in ds


def test_the_closed_phone_menu_is_not_in_the_tab_order() -> None:
    ds = _text(STATIC / "ds.js")
    assert "side.inert" in ds and "syncInert" in ds


def test_the_toast_waits_while_it_is_hovered_or_focused_and_clears_the_tab_bar() -> None:
    assert "onmouseenter" in _text(STATIC / "ds.js")
    css = _text(STATIC / "ds.css")
    assert re.search(r"\.toast\s*\{\s*bottom:\s*calc\(var\(--bottom-chrome\)", css)


def test_settings_tabs_are_complete_aria_tabs() -> None:
    page = _text(WEB / "templates" / "settingspage.html")
    # One template line draws every tab, so each has what the first has.
    tab = next(line for line in page.splitlines() if 'role="tab"' in line)
    assert 'aria-controls="pane"' in tab and 'aria-selected="false"' in tab
    assert len(re.findall(r'\("[a-z]+", "[^"]+"\)', page)) == 14
    assert 'role="tabpanel"' in page
    pane_line = next(line for line in page.splitlines() if 'id="pane"' in line)
    assert "aria-live" not in pane_line, "the whole pane must not be read out on every tab change"
    assert "tabIndex" in _text(STATIC / "settings.js")
    # Arrow keys, Home and End are the shared tablist keys every strip gets.
    shared = _text(STATIC / "chrome.js")
    assert all(key in shared for key in ("ArrowRight", "ArrowDown", "Home", "End"))


def test_the_agents_page_explains_a_missing_admin_key() -> None:
    misc = _text(STATIC / "agents.js")
    assert "needs an admin key" in misc and "e.status !== 403" in misc


def test_the_pill_style_is_shared_and_its_remove_target_is_big_enough() -> None:
    css = _text(STATIC / "ds.css")
    assert re.search(r"\.pill button\s*\{[^}]*min-width:\s*24px[^}]*min-height:\s*24px", css, re.S)
    assert not re.search(r"^\.pill\s*\{", _text(WEB / "templates" / "itempage.html"), re.M)


def test_buttons_and_links_with_the_btn_class_weigh_the_same() -> None:
    assert re.search(
        r"body\.v3 button\.btn\s*\{\s*font-weight:\s*var\(--fw-medium\)", _text(STATIC / "ds.css")
    )


def test_forced_colours_are_handled() -> None:
    assert "@media (forced-colors: active)" in _text(STATIC / "ds.css")


def test_status_mark_glyphs_follow_the_theme() -> None:
    ds = _text(STATIC / "ds.js") + _text(STATIC / "ds.css")
    assert ds.count("var(--surface") >= 2


def test_status_marks_have_no_hard_coded_white() -> None:
    ds = _text(STATIC / "ds.js")
    assert 'stroke="#fff"' not in ds and 'fill="#fff"' not in ds


def test_graph_page_controls_wrap_on_narrow_screens() -> None:
    page = _text(STATIC.parent / "templates" / "graphpage.html")
    assert '<div class="hstack wrap">' in page
    assert '<div style="display:flex;gap:8px">' not in page


def test_agents_forbidden_state_says_so_in_its_empty_state() -> None:
    """No subtitle on Agents; the forbidden state is one empty state naming the admin key."""
    misc = _text(STATIC / "agents.js")
    forbidden = misc[misc.index("e.status !== 403") :]
    assert "This page needs an admin key." in forbidden
    assert '$("sub")' not in misc
    page = _text(STATIC.parent / "templates" / "agentspage.html")
    assert "page_head(view_title, sub=none)" in page


def test_welcome_grid_cannot_be_wider_than_the_screen() -> None:
    css = _text(STATIC / "ds.css")
    block = css[css.index(".welcome-grid {") :].split("}", 1)[0]
    assert "grid-template-columns: minmax(0, 1fr)" in block


def test_a_refused_call_sends_the_browser_to_sign_in_once() -> None:
    ds = _text(STATIC / "ds.js")
    assert "NM.signIn = function" in ds
    assert "/settings/login?next=" in ds
    assert "nm-signin-at" in ds  # remembers it just redirected, so a refusal never loops
    assert "r.status === 401 && NM.needsKey(data)" in ds


def test_the_key_refusal_message_tells_the_user_how_to_sign_in() -> None:
    ds = _text(STATIC / "ds.js")
    assert "Sign in with the master key at /settings/login" in ds


def test_new_item_uses_a_fresh_session_per_opening_and_blocks_a_second_submit() -> None:
    ds = _text(STATIC / "ds.js")
    dialog = ds[ds.index("function wireNewItem") : ds.index("function wirePalette")]
    opening = dialog.split("function open(")[1].split("dlg.showModal()")[0]
    assert "qa = NM.quickAdd.session()" in opening
    assert "if (qa.busy()) return;" in dialog
    assert "NM.quickAdd.busyUi(form, form.elements.title, true)" in dialog
    assert "NM.quickAdd.busyUi(form, form.elements.title, false)" in dialog


def test_the_shared_quick_add_module_sends_one_key_per_request_and_loads_after_ds() -> None:
    quick = _text(STATIC / "quickadd.js")
    assert "idempotency_key = key" in quick and "NM.uniqueKey()" in quick
    assert "if (inflight) return inflight;" in quick
    shell = _text(WEB / "templates" / "shell.html")
    assert shell.index("/static/ds.js") < shell.index("/static/quickadd.js")


def test_the_today_capture_box_has_no_copy_of_the_create_pipeline() -> None:
    today = _text(STATIC / "today.js")
    assert "NM.quickAdd.session()" in today and "capture.busy()" in today
    assert "NM.server.items.create(" not in today.split("capture")[1].split("load();")[0]
    assert "NM.dateFor" not in today and "NM.parseCapture" not in today


def test_ticking_a_checkbox_sends_the_version_it_was_read_at() -> None:
    item, notes = _text(STATIC / "item.js"), _text(STATIC / "notes.js")
    assert "NM.itemActions.tickLine(id, cb, v.item.updated_at)" in item
    assert "NM.itemActions.tickLine(state.view.item.id, box, state.view.item.updated_at)" in notes
    assert "err.status !== 409" in item and "err.status !== 409" in notes


def test_activity_never_links_a_tag_change_to_an_item_page() -> None:
    admin = _text(STATIC / "admin.js")
    assert "function tagChange(e)" in admin and 'href="/tags"' in admin
    assert "tagChange(e) || " in admin
    # The verb for every op lives once, in ds.js, shared by Activity and Review.
    verbs = _text(STATIC / "ds.js")
    for verb in ("rename_tag", "merge_tag", "delete_tag", "restore_item", "unsnooze"):
        assert f"{verb}: " in verbs, verb


def test_the_item_page_says_an_item_is_gone_instead_of_a_raw_error() -> None:
    item = _text(STATIC / "item.js")
    assert "e.status !== 404" in item and "This item no longer exists" in item


def test_titles_are_isolated_from_the_text_around_them() -> None:
    css = _text(STATIC / "ds.css")
    rule = css[: css.index("unicode-bidi: plaintext")]
    for selector in (".title,", ".t-title,", ".note-title,", ".cal-chip span,", ".link,"):
        assert selector in rule[-600:], selector
    assert 'id="title" dir="auto"' in _text(WEB / "templates" / "itempage.html")
    assert 'id="note-title" dir="auto"' in _text(STATIC / "notes.js")


def test_the_api_keys_table_stacks_inside_its_panel_on_a_narrow_screen() -> None:
    settings = _text(STATIC / "settings.js")
    wrapped = (
        '<div class="panel u-scroll-x"><table class="grid stack-grid key-grid"><thead><tr><th>Key'
    )
    assert wrapped in settings
    assert 'NM.cellLabel("Last used")' in settings and 'NM.cellLabel("Expires")' in settings


def test_the_peeked_task_row_is_marked_current_not_selected_without_a_role() -> None:
    tasks = _text(STATIC / "tasks.js")
    assert "aria-current=\"' + (state.focus === t.id)" in tasks
    assert "aria-selected=\"' + (state.focus" not in tasks
    assert '.task[aria-current="true"]' in _text(STATIC / "ds.css")


def test_only_itemactions_talks_to_the_snooze_endpoints() -> None:
    """A3: pages snooze through NM.itemActions; nothing fakes an Undo with a one-minute snooze."""
    offenders = []
    for js in sorted(STATIC.glob("*.js")):
        if js.name == "itemactions.js":
            continue
        text = js.read_text(encoding="utf-8")
        if (
            "/snooze" in text
            and "NM.server.items" in text
            and re.search(r'"/snooze"|/snooze"', text)
        ):
            offenders.append(js.name)
        if re.search(r"snooze[^\n]{0,200}Date\.now\(\) \+ 60000", text):
            offenders.append(js.name + ":one-minute")
    assert offenders == []


def test_only_itemactions_calls_complete_archive_and_copy_endpoints() -> None:
    """B9: Complete, Reopen, Archive, Restore use NM.itemActions; copying uses NM.copyText."""
    offenders = []
    for js in sorted(STATIC.glob("*.js")):
        if js.name == "itemactions.js":
            continue
        text = js.read_text(encoding="utf-8")
        if re.search(
            r"""items/["'] \+ [\w.()\[\]"']+ \+ ["']/(done|undone|archive|restore)["']""", text
        ):
            offenders.append(f"{js.name}: direct call")
        if js.name != "settings.js" and "navigator.clipboard" in text:
            offenders.append(f"{js.name}: clipboard")
    assert offenders == []


def test_the_retired_legacy_shell_is_gone_and_nothing_points_at_it() -> None:
    """B10: app.js, app.css and base.html were unused leftovers of the first dashboard."""
    for gone in (STATIC / "app.js", STATIC / "app.css", WEB / "templates" / "base.html"):
        assert not gone.exists(), gone.name
    for path in [*sorted(STATIC.glob("*")), *sorted((WEB / "templates").rglob("*.html"))]:
        if path.suffix in {".js", ".css", ".html"}:
            text = path.read_text(encoding="utf-8")
            assert "/static/app.js" not in text and "/static/app.css" not in text, path.name
            assert 'extends "base.html"' not in text, path.name


def test_source_tags_have_no_native_tooltip_but_keep_their_name_for_screen_readers() -> None:
    text = shared_client.text()
    start = text.index("NM.srcTag = function")
    body = text[start : text.index("};", start)]
    assert 'title="' not in body and 'aria-label="' in body and 'data-tip="' in body


def test_shortcut_labels_are_not_hard_coded_per_platform() -> None:
    """C6: the command key is written once (NM.keyLabel or data-mod), never as a literal."""
    offenders = []
    for path in [*sorted(STATIC.glob("*.js")), *sorted((WEB / "templates").rglob("*.html"))]:
        if path.name in shared_client.NAMES:
            continue
        text = path.read_text(encoding="utf-8")
        if "⌘" in text or "<kbd>Ctrl</kbd>" in text:
            offenders.append(path.name)
    assert offenders == []


@pytest.mark.parametrize("script", sorted(STATIC.glob("*.js")), ids=lambda p: p.name)
def test_waiting_for_a_restart_goes_through_the_shared_helper(script: Path) -> None:
    # A bare waitForServer() is a ReferenceError: the first-run Done path then never reloads.
    assert not re.search(r"(?<![.\w])waitForServer\(", _text(script)), script.name
