"""Stylesheet rules for interaction: hover only where hovering exists, a visible highlight, targets
of at least 24 px, one select height, named transitions."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
CSS = (WEB / "static" / "ds.css").read_text(encoding="utf-8")
TEMPLATES = sorted((WEB / "templates").rglob("*.html"))
STYLE = re.compile(r"<style[^>]*>(.*?)</style>", re.S)


def _stylesheets() -> list[tuple[str, str]]:
    sheets = [("ds.css", CSS)]
    for template in TEMPLATES:
        for block in STYLE.findall(template.read_text(encoding="utf-8")):
            sheets.append((template.name, block))
    return sheets


def _rules_outside_hover_media(css: str) -> list[str]:
    """Selectors with :hover whose enclosing at-rules do not include (hover: hover)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found, stack, prelude = [], [], ""
    for char in css:
        if char == "{":
            head = " ".join(prelude.split())
            if (
                not head.startswith("@")
                and ":hover" in head
                and not any(re.search(r"hover:\s*hover", p) for p in stack)
            ):
                found.append(head)
            stack.append(head)
            prelude = ""
        elif char == "}":
            if stack:
                stack.pop()
            prelude = ""
        elif char == ";":
            prelude = ""
        else:
            prelude += char
    return found


def _block(css: str, selector: str) -> str:
    start = css.index(selector)
    return css[css.index("{", start) + 1 : css.index("}", start)]


FORCED = "@media (forced-colors: active) {"


def _forced_colours_blocks() -> list[tuple[int, str]]:
    """Each ``@media (forced-colors: active)`` block in ds.css: where it starts and its body."""
    blocks = []
    start = CSS.find(FORCED)
    while start != -1:
        depth, end = 0, start
        for end in range(CSS.index("{", start), len(CSS)):
            depth += {"{": 1, "}": -1}.get(CSS[end], 0)
            if depth == 0:
                break
        blocks.append((start, CSS[CSS.index("{", start) + 1 : end]))
        start = CSS.find(FORCED, end)
    return blocks


def _rules(css: str) -> list[tuple[list[str], str]]:
    """Innermost rules as (selectors, body), comments dropped."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [
        ([" ".join(s.split()) for s in head.split(",")], body)
        for head, body in re.findall(r"([^{};]+)\{([^{}]*)\}", css)
    ]


def test_the_scanner_finds_a_bare_hover_and_accepts_a_wrapped_one() -> None:
    assert _rules_outside_hover_media(".a:hover{color:red}") == [".a:hover"]
    assert _rules_outside_hover_media("@media (hover: hover){.a:hover{color:red}}") == []


@pytest.mark.parametrize(("name", "css"), _stylesheets(), ids=[n for n, _ in _stylesheets()])
def test_every_hover_rule_is_inside_a_hover_media_query(name: str, css: str) -> None:
    assert _rules_outside_hover_media(css) == [], name


@pytest.mark.parametrize(("name", "css"), _stylesheets(), ids=[n for n, _ in _stylesheets()])
def test_no_transition_animates_every_property(name: str, css: str) -> None:
    assert re.search(r"transition\s*:\s*all\b", css) is None, name


def test_scroll_padding_keeps_focus_clear_of_the_tab_bar() -> None:
    assert "scroll-padding-block:" in _block(CSS, "\nhtml {")


def test_the_hit_area_token_is_24px() -> None:
    assert "--hit: 24px;" in CSS


def test_checkboxes_are_drawn_18px_inside_a_24px_target() -> None:
    box = _block(CSS, 'body.v3 input[type="checkbox"] {')
    assert "width: var(--hit)" in box and "height: var(--hit)" in box
    assert "border: 3px solid transparent" in box  # 24 - 2 * 3 = 18 drawn


def test_switches_have_a_24px_tall_target() -> None:
    switch = _block(CSS, 'body.v3 input[type="checkbox"][role="switch"] {')
    assert "height: var(--hit)" in switch and "width: 40px" in switch


def test_a_tag_remove_button_is_at_least_24px() -> None:
    button = _block(CSS, ".pill button {")
    assert "min-width: 24px" in button and "min-height: 24px" in button


def test_the_keyboard_cursor_row_has_a_bar_as_well_as_a_tint() -> None:
    # Tasks' own cursor and the shared J/K cursor (NM.listKeys) look the same.
    assert '.task[aria-current="true"],\n.kb-cursor {' in CSS
    cursor = _block(CSS, ".kb-cursor {")
    assert "background: var(--picked)" in cursor and "inset 3px 0 0 var(--accent)" in cursor


def test_selects_take_their_height_from_one_token() -> None:
    assert "height: var(--select-h)" in _block(CSS, "body.v3 select.field {")
    inline = re.compile(r'<select[^>]*style="[^"]*height\s*:', re.I)
    sources = [*(WEB / "static").glob("*.js"), *TEMPLATES]
    assert [p.name for p in sources if inline.search(p.read_text(encoding="utf-8"))] == []


def test_a_select_never_grows_wider_than_a_fixed_cap() -> None:
    # A percentage cap does not limit a select's intrinsic width; it must be a length.
    assert "max-width: 320px" in _block(CSS, "body.v3 select.field {")


def test_every_select_is_a_styled_field() -> None:
    # The dropdown style hangs on select.field; a bare <select> would show the OS control.
    bare = re.compile(r"<select(?![^>]*class=\"[^\"]*\bfield\b)[^>]*>", re.I)
    sources = [*(WEB / "static").glob("*.js"), *TEMPLATES]
    assert [p.name for p in sources if bare.search(p.read_text(encoding="utf-8"))] == []


def test_a_select_draws_its_caret_in_theme_ink_instead_of_the_os_arrow() -> None:
    select = _block(CSS, "body.v3 select.field {")
    assert "appearance: none" in select
    assert "var(--ink-3)" in select and "padding-right" in select


def test_the_styled_open_list_is_kept_to_a_mouse_and_a_phone_keeps_its_picker() -> None:
    supports = CSS[CSS.index("@supports (appearance: base-select)") :]
    opt_in = supports.index("appearance: base-select;")
    assert "@media (hover: hover) and (pointer: fine)" in supports[:opt_in]
    assert "::picker(select)" in supports[:opt_in] + supports[opt_in : opt_in + 400]


def test_high_contrast_mode_gives_the_select_back_to_the_system() -> None:
    [(start, forced)] = [b for b in _forced_colours_blocks() if "body.v3 select.field {" in b[1]]
    rule = _block(forced, "body.v3 select.field {")
    assert "appearance: auto" in rule and "background-image: none" in rule
    # It must come after the drawn style, or the drawn caret wins on equal specificity.
    assert start > CSS.index("body.v3 select.field {")


# Focus shown another way: the command bar's caret, and the system-drawn list of a select.
OUTLINE_EXEMPT = {
    "body.v3 #palette-input:focus-visible",
    "body.v3 select.field option:hover",
    "body.v3 select.field option:focus-visible",
}


def test_every_focus_without_an_outline_gets_one_back_in_high_contrast() -> None:
    """Forced colours replace backgrounds and drop shadows: a focus drawn by a tint vanishes."""
    forced = "".join(body for _, body in _forced_colours_blocks())
    outside = CSS
    for _, body in _forced_colours_blocks():
        outside = outside.replace(body, "")
    restored = {s for selectors, body in _rules(forced) if "outline:" in body for s in selectors}
    bare = {
        s
        for selectors, body in _rules(outside)
        if re.search(r"outline:\s*(none|0)\b", body)
        for s in selectors
    }
    assert sorted(bare - OUTLINE_EXEMPT - restored) == []


def test_high_contrast_mode_marks_the_selected_tab_segment_and_cursor_row() -> None:
    forced = [r for _, body in _forced_colours_blocks() for r in _rules(body)]
    marked = {s: body for selectors, body in forced for s in selectors}
    for selector in (".tab-ink", ".seg-thumb"):
        assert "forced-color-adjust: none" in marked[selector]
    for selector in (".kb-cursor", '.task[aria-current="true"]'):
        assert "outline: 2px solid Highlight" in marked[selector]


def test_the_floating_add_button_reserves_room_at_the_end_of_lists() -> None:
    assert "--fab-clearance:" in CSS
    assert "padding-bottom: var(--fab-clearance)" in _block(CSS, "body.has-fab .main {")


def test_phone_tab_strips_stay_on_one_line() -> None:
    phone = CSS[CSS.index("@media (max-width: 599.98px) {\n  :root {") :]
    tabs = _block(phone, "  .tabs {")
    assert "flex-wrap: nowrap" in tabs and "overflow-x: auto" in tabs


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _tokens(selector: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", _block(CSS, selector)))


@pytest.mark.parametrize(
    "selector", [':root,\n:root[data-theme="light"]', ':root[data-theme="dark"]']
)
def test_the_hover_tint_stands_out_from_the_surfaces(selector: str) -> None:
    tokens = _tokens(selector)
    assert _contrast(tokens["--hover"], tokens["--surface"]) >= 1.3
    assert _contrast(tokens["--hover"], tokens["--bg"]) >= 1.3


_PALETTES = (
    ':root,\n:root[data-theme="light"]',
    ':root[data-theme="dark"]',
    ':root[data-palette="paper"]:not([data-theme="dark"])',
    ':root[data-palette="paper"][data-theme="dark"]',
    ':root[data-palette="console"]:not([data-theme="dark"])',
    ':root[data-palette="console"][data-theme="dark"]',
)


@pytest.mark.parametrize("selector", _PALETTES)
def test_a_calendar_chip_hover_edge_stands_out_in_every_palette(selector: str) -> None:
    tokens = {**_tokens(_PALETTES[0]), **_tokens(selector)}
    hover = _block(CSS, '  body[data-page="upcoming"] .cal-chip:hover {')
    assert "var(--line-ctl)" in hover
    for fill in ("--selected", "--wait-soft"):
        assert _contrast(tokens["--line-ctl"], tokens[fill]) >= 1.3, (selector, fill)


def test_every_modal_dims_the_page_with_one_scrim_token() -> None:
    assert "background: var(--scrim)" in _block(CSS, "dialog::backdrop {")
    assert "--scrim:" in CSS
    # No dialog dims differently: a ::backdrop rule may animate, never set its own colour.
    for match in re.finditer(r"[^{}]*::backdrop[^{}]*\{([^}]*)\}", CSS):
        if "background" in match.group(1):
            assert "var(--scrim)" in match.group(1), match.group(0).strip()


def test_the_selection_bar_overlays_the_page_instead_of_pushing_the_list() -> None:
    bar = _block(CSS, ".bulkbar {")
    assert "position: fixed" in bar and "position: sticky" not in bar


def test_a_task_rows_box_is_drawn_only_while_picking() -> None:
    block = _block(CSS, '.task-list:not(.selecting) .task > input[type="checkbox"] {')
    assert "display: none" in block


def test_the_peek_lies_over_the_list_and_never_narrows_it() -> None:
    assert "height: 0" in _block(CSS, ".peek-dock {")
    assert "position: absolute" in _block(CSS, ".task-peek {")


def test_a_lasting_status_is_a_slim_chip() -> None:
    assert "--chip-h: 28px;" in CSS
    assert "min-height: var(--chip-h)" in _block(CSS, ".status-chip {")


def test_a_text_style_button_has_no_native_chrome_and_a_24px_target() -> None:
    rule = _block(CSS, "button.link {")
    assert "background: none" in rule and "border: 0" in rule
    assert "min-height: 24px" in rule


def test_a_long_name_in_a_table_wraps_instead_of_widening_the_table() -> None:
    assert "overflow-wrap: anywhere" in _block(CSS, "table.grid td .t-title {")


def test_the_tree_on_a_phone_has_no_header_and_no_side_columns() -> None:
    phone = CSS[CSS.index(".tree-grid thead,") :]
    assert phone.index("display: none") < phone.index("}")
    graph = (WEB / "static" / "graph.js").read_text(encoding="utf-8")
    assert 'class="grid tree-grid"' in graph and "t-rel" in graph and "t-prog" in graph


def test_the_archive_selection_bar_overlays_the_list_like_tasks() -> None:
    page = (WEB / "templates" / "archivepage.html").read_text(encoding="utf-8")
    assert '<div id="bulk" class="bulkbar" hidden role="status"></div>' in page
    js = (WEB / "static" / "archive.js").read_text(encoding="utf-8")
    assert "bar.style.display" not in js


def test_a_phone_page_head_gives_its_actions_their_own_row() -> None:
    """The length of the count line must not wrap the actions and move the page."""
    assert ".page-head > :last-child:not(:first-child) {\n    flex: 1 1 100%;" in CSS


@pytest.mark.parametrize(
    ("template", "marker"),
    [
        ("adminpage.html", 'id="proj-seg"'),
        ("itempage.html", 'id="hist-tabs"'),
        ("tasks.html", 'aria-label="Task views"'),
    ],
)
def test_a_control_that_picks_which_part_of_a_list_you_see_is_a_tab_strip(
    template: str, marker: str
) -> None:
    """Tabs switch the subset being read; the segmented control is for how it is shown."""
    html = (WEB / "templates" / template).read_text(encoding="utf-8")
    tag = html[html.rindex("<", 0, html.index(marker)) : html.index(">", html.index(marker))]
    assert re.search(r'class="tabs( ink)?[ "]', tag) and 'role="tablist"' in tag


MOTION = CSS[CSS.index("/* --- motion (claudedocs/motion-audit.md)") :]
MOTION_CODE = re.sub(r"/\*.*?\*/", "", MOTION, flags=re.S)


def test_the_motion_block_uses_the_shared_tokens_not_literal_times() -> None:
    assert re.findall(r"(?<![\w-])\d+(?:\.\d+)?m?s\b", MOTION_CODE) == []
    assert "transition: all" not in MOTION_CODE


def test_motion_keyframes_move_only_transform_and_opacity() -> None:
    frames = re.findall(r"@keyframes [\w-]+ \{(.*?)\n\}", MOTION_CODE, flags=re.S)
    assert frames
    for body in frames:
        assert re.findall(r"(?:width|height|top|left|right|bottom|margin|padding)\s*:", body) == []


def test_every_motion_in_the_block_is_switched_off_for_reduced_motion() -> None:
    reduced = MOTION[MOTION.index("@media (prefers-reduced-motion: reduce)") :]
    for selector in (
        ".tab-ink",
        ".seg-thumb",
        ".swap-l",
        ".menu",
        "dialog.closing",
        ".grow svg.chart rect",
        ".grow .bar-fill",
        ".fill-in",
        ".ticked:checked::after",
    ):
        assert selector in reduced, selector


def test_first_paint_motion_plays_once_and_skips_reduced_motion() -> None:
    """Bars grow, figures count and lists fade in on the first draw only, never on a redraw."""
    ds = (WEB / "static" / "charts.js").read_text(encoding="utf-8")
    insights = (WEB / "static" / "insights.js").read_text(encoding="utf-8")
    for helper in ("NM.growIn = function", "NM.countUp = function"):
        body = ds[ds.index(helper) : ds.index("};", ds.index(helper))]
        assert "calm.matches" in body, helper
    assert 'host.classList.remove("grow")' in ds
    assert "if (host.__painted) return;" in insights


def test_only_strips_that_opt_in_get_a_sliding_ink() -> None:
    tasks = (WEB / "templates" / "tasks.html").read_text(encoding="utf-8")
    assert 'class="tabs ink' in tasks
    # Settings slides the row tint beside the page; on a phone its sections are a list, with no ink.
    narrow = CSS[CSS.index("/* Without room for two panes the tabs are the page") :]
    assert ".settings-layout .tab-ink {\n    display: none;" in narrow


def test_a_vertical_strip_slides_a_highlight_instead_of_marking_the_tab() -> None:
    """Settings when wide: NM.ink slides a thumb by transform; the tab's own mark is a fallback."""
    chrome = (WEB / "static" / "chrome.js").read_text(encoding="utf-8")
    assert 'host.getAttribute("aria-orientation") === "vertical"' in chrome
    assert '"aria-orientation"] });' in chrome  # a strip that turns is placed again
    ink = _rule(".tab-ink.tab-ink-v")
    assert "background: var(--selected);" in ink and "inset 2px 0 0 var(--accent)" in ink
    assert '.settings-layout .tabs:not(.has-ink) .tab[aria-selected="true"] {' in CSS
    marked = {
        s: body
        for _, block in _forced_colours_blocks()
        for sels, body in _rules(block)
        for s in sels
    }
    assert "outline: 2px solid Highlight" in marked[".tab-ink.tab-ink-v"]


def test_the_settings_tabs_keep_the_shared_press_transform() -> None:
    """Settings' own tab transition lists its colours; it must still ease the :active scale."""
    at = CSS.index('  body[data-page="settings"] .settings-layout .tab {\n    transition:')
    rule = CSS[at : CSS.index("}", at)]
    assert "transform var(--t-fast) var(--ease)" in rule


def test_motion_helpers_load_with_ds_js_for_pages_without_the_shell() -> None:
    """The first-run steps load ds.js without chrome.js; the helpers live in ds.js, once."""
    ds = (WEB / "static" / "ds.js").read_text(encoding="utf-8")
    chrome = (WEB / "static" / "chrome.js").read_text(encoding="utf-8")
    for helper in ("NM.reduceMotion = function", "NM.swapIn = function", "NM.fillIn = function"):
        assert helper in ds and helper not in chrome, helper
    steps = (WEB / "templates" / "setupsteps.html").read_text(encoding="utf-8")
    assert "/static/ds.js" in steps and "/static/chrome.js" not in steps


@pytest.mark.parametrize(
    ("path", "call"),
    [
        ("static/item.js", 'NM.ink.sync($("page"), true);'),
        ("static/item.js", 'NM.fillIn($("page"));'),
        ("static/item.js", 'NM.swapIn($("hist"), direction);'),
        ("static/settings.js", "NM.swapIn(pane, step);"),
        (
            "static/reach.js",
            "NM.swapIn(el.querySelector('[data-setup-step=\"' + n + '\"]'), n > from ? 1 : -1);",
        ),
        ("static/reach.js", "NM.fillIn(internet);"),
        ("static/reach.js", "NM.fillIn(el);"),
        ("static/settings.js", "NM.fillIn(more);"),
        ("static/webhooks.js", 'NM.fillIn(card.querySelector(".wh-log"));'),
        ("static/automations.js", 'NM.fillIn(card.querySelector(".wh-log"));'),
    ],
)
def test_a_switch_or_reveal_moves_through_the_shared_helpers(path: str, call: str) -> None:
    assert call in (WEB / path).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("path", "call"),
    [
        ("static/comments.js", 'NM.reconcile(host, shown.map(row).join(""));'),
        ("static/settings.js", 'NM.reconcile(pane.querySelector("tbody[data-key-rows]"), rows);'),
        ("static/webhooks.js", "NM.reconcile(pane, html);"),
        ("static/automations.js", "NM.reconcile(pane, html);"),
        ("static/item.js", 'NM.reconcile($("tags"), v.tag_names.map('),
        ("static/item.js", 'NM.reconcile(host, rows.join(""));'),
        ("static/attachments.js", "NM.reconcile(grid, cards);"),
    ],
)
def test_lists_that_change_in_place_update_their_rows_by_key(path: str, call: str) -> None:
    """A row added or removed fades (row-in, row-out) instead of the whole list redrawing."""
    assert call in (WEB / path).read_text(encoding="utf-8")


# Every strip that switches between parts of one list, wherever it is drawn.
INK_STRIPS = [
    ("templates/adminpage.html", 'id="tabs" aria-label="Who"'),
    ("templates/itempage.html", 'id="hist-tabs"'),
    ("templates/settingspage.html", 'aria-label="Settings sections"'),
    ("templates/agentspage.html", 'aria-label="Agents page"'),
    ("static/records.js", 'role="tablist" aria-label="Who"'),
    ("static/search.js", 'role="tablist" aria-label="Search in"'),
]


@pytest.mark.parametrize(("path", "marker"), INK_STRIPS)
def test_every_tab_strip_that_switches_a_list_slides_its_ink(path: str, marker: str) -> None:
    text = (WEB / path).read_text(encoding="utf-8")
    at = text.index(marker)
    tag = text[text.rindex("<div", 0, at) : at]
    assert re.search(r'class="tabs ink[ "]', tag), (path, tag)


@pytest.mark.parametrize(
    ("path", "call"),
    [
        (
            "static/records.js",
            "NM.ink.sync(body.querySelector('[data-section=\"history\"]'), true);",
        ),
        ("static/search.js", "NM.ink.sync(host);"),
        ("static/agents.js", "if (on) NM.ink.sync(strip, true);"),
    ],
)
def test_a_strip_drawn_after_the_first_paint_places_its_ink(path: str, call: str) -> None:
    """NM.ink places strips present at first paint; one drawn or shown later places its own."""
    assert call in (WEB / path).read_text(encoding="utf-8")


def test_the_phone_task_sheets_leave_with_their_own_exit() -> None:
    """Their open rule out-specifies dialog.closing; without their own exit they just vanish."""
    exits = re.findall(
        r'body\[data-page="tasks"\] dialog\.sheet\.closing,\n\s*body\[data-page="tasks"\] '
        r"dialog\.peek-sheet\.closing \{\n\s*animation: sheet-out var\(--t-fast\)",
        CSS,
    )
    assert len(exits) == 2  # the phone sheet block and the peek-sheet block
    assert "@keyframes sheet-out {\n  to {\n    transform: translateY(100%);" in CSS
    reduced = CSS[CSS.index("@keyframes sheet-out") :]
    reduced = reduced[reduced.index("@media (prefers-reduced-motion: reduce)") :]
    assert "dialog.peek-sheet.closing {\n    animation: none;" in reduced[:600]


def test_a_fourth_toast_sends_the_oldest_away_the_normal_way() -> None:
    """The oldest toast leaves through its own exit, and toasts already leaving are not counted."""
    ds = (WEB / "static" / "ds.js").read_text(encoding="utf-8")
    assert "return !t.nmLeaving;" in ds
    assert "staying[k].nmRemove();" in ds
    assert "toastStack.removeChild(toastStack.firstChild)" not in ds


def _static_js() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted((WEB / "static").glob("*.js"))}


def test_inline_styles_in_scripts_carry_only_data() -> None:
    """Script style attributes carry only measured widths, indents, zoom or custom properties."""
    allowed = {"width", "padding-left", "transform"}
    hits = [
        f"{name}: {prop}"
        for name, text in _static_js().items()
        for attr in re.findall(r"style=\\?[\"']([^\"'\\]*)", text)
        for prop in re.findall(r"(?:^|;)\s*([a-z-]+)\s*:", attr)
        if prop not in allowed and not prop.startswith("--")
    ]
    assert hits == []


def test_scripts_set_no_literal_font_size() -> None:
    """Sizes come from the --fs-* tokens in ds.css, never a px value in a script's markup."""
    literal = re.compile(r"font-size(:\s*\d+px|=[\"']\d)")
    hits = [name for name, text in _static_js().items() if literal.search(text)]
    assert hits == []


@pytest.mark.parametrize(
    "bare",
    [
        'NM.toast(pinned ? "Unpinned" : "Pinned"',
        'NM.toast("Saved")',
        'NM.toast("Linked")',
        '"Target set")',
        "Due date set on ",
        "NM.toast(NM.REVIEW.undone)",
        "NM.toast(accept ? NM.REVIEW.kept : NM.REVIEW.undone)",
    ],
)
def test_toasts_name_the_item(bare: str) -> None:
    assert [name for name, text in _static_js().items() if bare in text] == []


def test_deleting_a_tag_names_how_many_items_carry_it() -> None:
    admin = _static_js()["admin.js"]
    delete = re.search(r"function deleteTag\(name\) \{.*?\n  \}", admin, re.S)
    assert delete is not None and "item_count" in delete.group() and "itemsLine" in delete.group()


def test_no_transition_animates_layout() -> None:
    """Motion moves only transform and opacity (motion-audit principle 3), never layout."""
    layout = re.compile(r"\b(width|height|left|right|top|bottom|margin|padding)\b")
    found = [
        " ".join(value.split())
        for value in re.findall(r"transition(?:-property)?\s*:\s*([^;]+);", CSS)
        if layout.search(value)
    ]
    assert found == []


def test_lists_panes_and_the_calendar_are_not_live_regions() -> None:
    # A live list is read again, row by row, on each render; pages say a count via NM.announce.
    templates = Path(__file__).parents[2] / "src" / "notesmcp" / "web" / "templates"
    live = [
        f"{path.name}:{number}"
        for path in sorted(templates.glob("*.html"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        for tag in re.findall(r"<(?:div|section|ul|ol|table)\b[^>]*aria-live[^>]*>", line)
        if 'role="status"' not in tag
    ]
    assert live == []
    shell = (templates / "shell.html").read_text(encoding="utf-8")
    assert '<div id="sr-status" class="sr-only" role="status"' in shell


FILLS_DIALOG = re.compile(r"\b(?:\w*[dD]ialog|dlg|d)\.innerHTML\s*=|show\(dlg,")


def test_a_dialog_filled_by_a_script_is_named_by_its_heading() -> None:
    """A screen reader reads "Delete Planner?", not the fixed word "Agent", for a shared dialog."""
    empty = re.compile(r"<dialog\b([^>]*)></dialog>")
    fixed = [
        f"{t.name}: {attrs.strip()}"
        for t in TEMPLATES
        for attrs in empty.findall(t.read_text(encoding="utf-8"))
        if "aria-labelledby" not in attrs
    ]
    assert fixed == []
    unnamed = [
        f"{p.name}:{n}"
        for p in sorted((WEB / "static").glob("*.js"))
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if '<h2 class="h2 u-dialog-title">' in line and FILLS_DIALOG.search(line)
    ]
    assert unnamed == [], "give a dialog heading the id its dialog's aria-labelledby names"


def test_no_rule_matches_the_whole_page_through_has() -> None:
    """A :has() on <body> re-matches on each list change; JS sets a class instead."""
    assert not re.search(r"\bbody(\[[^\]]*\])*:has\(", CSS)
    assert "body.has-bulkbar .main {" in CSS
    for page in ("tasks.js", "archive.js", "records.js"):
        js = (WEB / "static" / page).read_text(encoding="utf-8")
        assert "NM.showBulkbar(bar," in js and "bar.hidden =" not in js, page


def test_text_boxes_grow_through_css_where_it_can() -> None:
    """Measuring a textarea on each key forces a layout; field-sizing grows it without one."""
    sized = CSS[CSS.index("@supports (field-sizing: content)") :]
    for box in (".ac-box", ".title-in", "#body-text", ".note-body-in"):
        assert box in sized[: sized.index("}")], box
    for page in ("agentchats.js", "item.js", "notes.js"):
        js = (WEB / "static" / page).read_text(encoding="utf-8")
        assert 'style.height = "auto"' not in js, page
    chats = (WEB / "static" / "agentchats.js").read_text(encoding="utf-8")
    assert 'window.addEventListener("resize", fitPhone)' not in chats


def _rule(selector: str) -> str:
    """The body of the first top-level rule whose selector is exactly ``selector``."""
    at = CSS.index("\n" + selector + " {\n") + 1
    return CSS[at : CSS.index("\n}", at)]


def test_chat_and_tag_details_match_android() -> None:
    """Same patterns as Android: a small-cornered needs-you badge, an unread chat marked by its dot
    alone, a search match tinted (not bold), a mention without weight, 4 px source tag sides."""
    assert "border-radius: var(--r-sm);" in _rule(".ac-badge")
    assert ".ac-row.unread .ac-row-title" not in CSS
    assert "background: var(--accent-soft);" in _rule(".ac-hit-text mark")
    assert "font-weight: var(--fw-medium);" in _rule(".ac-hit-text b")
    assert "font-weight" not in _rule(".md .mention")
    assert "padding: 1px 4px;" in _rule(".src-tag")
