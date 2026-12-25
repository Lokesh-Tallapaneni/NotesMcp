"""The design tokens in ds.css match the foundations board (colour, radii, motion, type)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CSS = (
    Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "ds.css"
).read_text(encoding="utf-8")


def _block(selector: str) -> dict[str, str]:
    start = CSS.index(selector)
    body = CSS[CSS.index("{", start) + 1 : CSS.index("}", start)]
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", body))


LIGHT = _block(':root,\n:root[data-theme="light"]')
DARK = _block(':root[data-theme="dark"]')
PAPER_LIGHT = {**LIGHT, **_block(':root[data-palette="paper"]:not([data-theme="dark"])')}
PAPER_DARK = {**LIGHT, **DARK, **_block(':root[data-palette="paper"][data-theme="dark"]')}
CONSOLE_BASE = _block(':root[data-palette="console"] ')
CONSOLE_LIGHT = {
    **LIGHT,
    **CONSOLE_BASE,
    **_block(':root[data-palette="console"]:not([data-theme="dark"])'),
}
CONSOLE_DARK = {
    **LIGHT,
    **DARK,
    **CONSOLE_BASE,
    **_block(':root[data-palette="console"][data-theme="dark"]'),
}


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("--bg", "#fafafa"),
        ("--surface", "#ffffff"),
        ("--sidebar", "#f4f4f5"),
        ("--selected", "#d6d6da"),
        ("--ink", "#171717"),
        ("--ink-2", "#525252"),
        ("--ink-3", "#59595e"),
        ("--line-ctl", "#8b8b92"),
        ("--line-strong", "#a1a1a8"),
        ("--accent", "#2f5bd3"),
        ("--signal", "#c0362c"),
        ("--wait", "#8a5a00"),
        ("--positive", "#2c7a45"),
        ("--agent", "#3d6b73"),
    ],
)
def test_light_colours_match_the_board(token: str, value: str) -> None:
    assert LIGHT[token] == value


@pytest.mark.parametrize(
    ("token", "value"),
    [
        ("--bg", "#141415"),
        ("--ink", "#ededed"),
        ("--accent", "#7a9cf0"),
        ("--signal", "#f0736a"),
        ("--wait", "#e0b25a"),
        ("--positive", "#5cc28a"),
        ("--agent", "#7fb5bd"),
    ],
)
def test_dark_colours_match_the_board(token: str, value: str) -> None:
    assert DARK[token] == value


def test_every_light_colour_has_a_dark_pair() -> None:
    colours = {k for k, v in LIGHT.items() if v.startswith("#") or v.startswith("rgba")}
    assert colours - set(DARK) == set()


def test_radii_and_motion_match_the_board() -> None:
    assert (LIGHT["--r-sm"], LIGHT["--r-ctl"], LIGHT["--r-panel"], LIGHT["--r-dialog"]) == (
        "4px",
        "8px",
        "12px",
        "16px",
    )
    assert (LIGHT["--t-fast"], LIGHT["--t-base"], LIGHT["--t-slow"]) == ("120ms", "180ms", "200ms")
    assert LIGHT["--ease"] == "cubic-bezier(0.22, 1, 0.36, 1)"
    assert "--ease-out" not in LIGHT and "--t-hold" not in LIGHT


def test_reduced_motion_drops_movement_but_keeps_fades_and_colour() -> None:
    block = CSS[CSS.index("@media (prefers-reduced-motion: reduce)") :]
    block = block[: block.index("}\n}") + 3]
    assert "transition: none !important" not in block and "animation: none !important" not in block
    props = block[
        block.index("transition-property") : block.index(
            "!important", block.index("transition-property")
        )
    ]
    assert "opacity" in props and "background-color" in props and "transform" not in props


@pytest.mark.parametrize(
    ("selector", "role", "definition"),
    [
        (
            ".page-title {",
            "--type-title",
            "var(--fw-medium) var(--fs-title) / 36px var(--font-display)",
        ),
        (
            ".meta {",
            "--type-caption",
            "var(--fw-regular) var(--fs-caption) / 16px var(--font-meta)",
        ),
        (
            "h2:where(.h2) {",
            "--type-h2",
            "var(--fw-medium) var(--fs-read) / 24px var(--font-display)",
        ),
        # Console's caption face is mono; a caption that is a sentence keeps the interface face.
        (
            ".meta.prose {",
            "--type-caption-prose",
            "var(--fw-regular) var(--fs-caption) / 16px var(--font-ui)",
        ),
    ],
)
def test_type_roles_match_the_board(selector: str, role: str, definition: str) -> None:
    body = CSS[CSS.index(selector) : CSS.index("}", CSS.index(selector))]
    assert LIGHT[role] == definition
    assert f"font: var({role})" in body


def test_body_text_is_13_over_20_in_the_ui_font() -> None:
    body = CSS[CSS.index("body.v3 {") : CSS.index("}", CSS.index("body.v3 {"))]
    assert "font: var(--type-ui)" in body
    assert LIGHT["--type-ui"] == "var(--fw-regular) var(--fs-small) / 20px var(--font-ui)"


_TEMPLATES = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "templates"
_LITERAL_TYPE = re.compile(r"font-size\s*:|font-weight\s*:\s*\d|(?<![-\w])font\s*:\s*\d")


def test_type_is_defined_once_in_the_root_tokens() -> None:
    """Rules use a --type-* role or a --fw-* weight; sizes and weights are written only in :root."""
    root_end = CSS.index("}", CSS.index(':root[data-theme="dark"] {'))
    rules = re.sub(r"@font-face\s*\{[^}]*\}", "", CSS[root_end:])
    sheets = {"ds.css": rules}
    for path in [*_TEMPLATES.glob("*.html"), *_TEMPLATES.glob("*/*.html")]:
        sheets[path.name] = path.read_text(encoding="utf-8")
    offenders = [
        f"{name}: {m.group(0)}"
        for name, text in sheets.items()
        for m in _LITERAL_TYPE.finditer(text)
    ]
    assert offenders == []


_STATIC = _TEMPLATES.parent / "static"
# An svg <text> written by a script takes its type from a class too, not a font attribute.
_LITERAL_SVG_TYPE = re.compile(r"font-(?:size|weight)\s*=\s*[\"']?\d")
# The chart scripts still size their axis labels in svg units; they move to classes with the charts.
_SVG_TYPE_NOT_YET = {"charts.js", "project.js"}


def test_scripts_markup_carries_no_literal_type() -> None:
    """Markup built in scripts follows the rule for templates: a class with a role, no literal."""
    offenders = []
    for path in sorted(_STATIC.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        found = list(_LITERAL_TYPE.finditer(text))
        if path.name not in _SVG_TYPE_NOT_YET:
            found += list(_LITERAL_SVG_TYPE.finditer(text))
        offenders += [f"{path.name}: {m.group(0)}" for m in found]
    assert offenders == []


@pytest.mark.parametrize(("theme", "tokens"), [("light", LIGHT), ("dark", DARK)])
def test_text_on_the_accent_is_readable(theme: str, tokens: dict[str, str]) -> None:
    assert _contrast(tokens["--on-accent"], tokens["--accent"]) >= 4.5
    assert _contrast(tokens["--accent"], tokens["--bg"]) >= 4.5, "the accent is also link text"


def _luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize(("theme", "tokens"), [("light", LIGHT), ("dark", DARK)])
def test_waiting_chips_are_readable_in_both_themes(theme: str, tokens: dict[str, str]) -> None:
    assert "--wait-soft" in tokens, f"--wait-soft is missing from the {theme} theme"
    assert _contrast(tokens["--ink"], tokens["--wait-soft"]) >= 4.5


@pytest.mark.parametrize(("theme", "tokens"), [("light", LIGHT), ("dark", DARK)])
def test_every_soft_background_keeps_body_text_readable(theme: str, tokens: dict[str, str]) -> None:
    for name, value in tokens.items():
        if name.endswith("-soft") and value.startswith("#"):
            assert _contrast(tokens["--ink"], value) >= 4.5, f"{name} in {theme}"


def _colour_tokens(tokens: dict[str, str]) -> set[str]:
    return {k for k, v in tokens.items() if v.startswith("#")}


PALETTE_BLOCKS = [
    ':root[data-palette="paper"]:not([data-theme="dark"])',
    ':root[data-palette="paper"][data-theme="dark"]',
    ':root[data-palette="console"]:not([data-theme="dark"])',
    ':root[data-palette="console"][data-theme="dark"]',
]
READABLE = [
    ("paper light", PAPER_LIGHT),
    ("paper dark", PAPER_DARK),
    ("console light", CONSOLE_LIGHT),
    ("console dark", CONSOLE_DARK),
]


@pytest.mark.parametrize("selector", PALETTE_BLOCKS)
def test_each_palette_sets_every_colour_itself(selector: str) -> None:
    """A palette overrides each graphite colour, so no grey or cobalt leaks into it."""
    assert _colour_tokens(LIGHT) - set(_block(selector)) == set()


def test_paper_keeps_the_board_it_shipped_with() -> None:
    assert (PAPER_LIGHT["--bg"], PAPER_LIGHT["--ink"], PAPER_LIGHT["--accent"]) == (
        "#f4f3ef",
        "#16140f",
        "#16140f",
    )
    assert (PAPER_DARK["--bg"], PAPER_DARK["--ink"], PAPER_DARK["--accent"]) == (
        "#141311",
        "#ece8df",
        "#ece8df",
    )
    assert (PAPER_LIGHT["--r-ctl"], PAPER_LIGHT["--r-panel"]) == ("6px", "10px")


def test_console_brings_back_its_ledger_type_and_rose_accent() -> None:
    assert (CONSOLE_LIGHT["--bg"], CONSOLE_DARK["--bg"]) == ("#f6f3ec", "#12100e")
    assert (CONSOLE_LIGHT["--accent"], CONSOLE_DARK["--accent"]) == ("#b8324a", "#e8677a")
    assert CONSOLE_BASE["--font-display"].startswith('"Fraunces"')
    assert CONSOLE_BASE["--font-meta"].startswith('"IBM Plex Mono"')
    assert CONSOLE_BASE["--font-ui"].startswith('"Inter Tight"')


def test_titles_labels_and_figures_take_the_palette_families() -> None:
    assert LIGHT["--type-title"].endswith("var(--font-display)")
    assert LIGHT["--type-heading"].endswith("var(--font-display)")
    assert LIGHT["--type-caption"].endswith("var(--font-meta)")
    assert LIGHT["--type-figure"].endswith("var(--font-num)")
    assert (
        LIGHT["--font-display"] == LIGHT["--font-meta"] == LIGHT["--font-num"] == "var(--font-ui)"
    )


@pytest.mark.parametrize(("theme", "tokens"), READABLE)
def test_every_palette_stays_readable(theme: str, tokens: dict[str, str]) -> None:
    assert _contrast(tokens["--on-accent"], tokens["--accent"]) >= 4.5, theme
    assert _contrast(tokens["--accent"], tokens["--bg"]) >= 4.5, theme
    assert _contrast(tokens["--hover"], tokens["--surface"]) >= 1.3, theme
    assert _contrast(tokens["--hover"], tokens["--bg"]) >= 1.3, theme
    for name in ("--ink-2", "--ink-3", "--signal", "--wait", "--positive"):
        assert _contrast(tokens[name], tokens["--bg"]) >= 4.5, (theme, name)
        assert _contrast(tokens[name], tokens["--surface"]) >= 4.5, (theme, name)


def test_the_server_renders_the_saved_palette_on_every_page() -> None:
    for name in ("shell.html", "authbase.html"):
        head = (_TEMPLATES / name).read_text(encoding="utf-8")
        assert 'data-palette="{{ palette }}"' in head.splitlines()[1], name
        assert "nm-palette" not in head, (
            f"{name}: the palette lives on the server, not in the browser"
        )


ALL_SIX = [("graphite light", LIGHT), ("graphite dark", DARK), *READABLE]
# Hover and selection tints sit on the page, on panels and on the sidebar.
TINTED = [
    (tint, ground)
    for tint in ("--hover", "--selected")
    for ground in ("--surface", "--bg", "--sidebar")
]


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
@pytest.mark.parametrize(("tint", "ground"), TINTED)
def test_every_hover_and_selection_tint_is_visible(
    theme: str, tokens: dict[str, str], tint: str, ground: str
) -> None:
    assert _contrast(tokens[tint], tokens[ground]) >= 1.3, (theme, tint, ground)


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
@pytest.mark.parametrize("ground", ["--hover", "--selected"])
def test_muted_text_stays_readable_on_a_hovered_or_chosen_row(
    theme: str, tokens: dict[str, str], ground: str
) -> None:
    assert _contrast(tokens["--ink-3"], tokens[ground]) >= 4.5, (theme, ground)


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
def test_the_overdue_chip_is_readable(theme: str, tokens: dict[str, str]) -> None:
    assert _contrast(tokens["--signal"], tokens["--signal-soft"]) >= 4.5, theme


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
def test_secondary_text_keeps_seven_to_one_on_panels(theme: str, tokens: dict[str, str]) -> None:
    assert _contrast(tokens["--ink-2"], tokens["--surface"]) >= 7, theme


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
def test_row_dividers_stay_visible(theme: str, tokens: dict[str, str]) -> None:
    assert _contrast(tokens["--line"], tokens["--surface"]) >= 1.2, theme


def _created_series_token() -> str:
    charts = (_TEMPLATES.parent / "static" / "charts.js").read_text(encoding="utf-8")
    found = re.search(r'"var\((--[\w-]+)\)", L\.title\(b, "created"\)', charts)
    assert found, "the Created bars are drawn by NM.flowChart"
    return found.group(1)


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
def test_the_created_bars_are_a_visible_graphic(theme: str, tokens: dict[str, str]) -> None:
    """WCAG 1.4.11: a chart's only data mark needs 3:1 against its card."""
    assert _contrast(tokens[_created_series_token()], tokens["--surface"]) >= 3, theme


def _rule(selector: str) -> str:
    start = CSS.index(selector + " {")
    return CSS[start : CSS.index("}", start)]


@pytest.mark.parametrize(("theme", "tokens"), ALL_SIX)
def test_an_off_switch_shows_its_edge(theme: str, tokens: dict[str, str]) -> None:
    """WCAG 1.4.11: the off track needs a 3:1 edge; its fill alone is under 3:1 in most palettes."""
    off = _rule('body.v3 input[type="checkbox"][role="switch"]')
    assert "box-shadow: inset 0 0 0 1px var(--line-ctl)" in off
    assert _contrast(tokens["--line-ctl"], tokens["--surface"]) >= 3, theme


_WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
# Below every palette's --r-sm (Console's is 2px), so a hairline corner never breaks a palette.
_RADIUS_LITERALS_ALLOWED = {"0", "1px", "2px", "999px", "50%"}


def _web_sources() -> list[Path]:
    static = _WEB / "static"
    templates = sorted((_WEB / "templates").glob("*.html"))
    return [static / "ds.css", *sorted(static.glob("*.js")), *templates]


def test_every_custom_property_the_styles_use_is_defined() -> None:
    """A var() of an undefined name silently falls back; Upcoming's grid kept 12px corners so."""
    sources = "".join(p.read_text(encoding="utf-8") for p in _web_sources())
    used = set(re.findall(r"var\((--[\w-]+)", CSS))
    defined = set(re.findall(r"(--[\w-]+)\s*:", sources)) | set(
        re.findall(r"setProperty\(\s*['\"](--[\w-]+)", sources)
    )
    assert sorted(used - defined) == []


def test_corner_radii_come_from_the_palette_tokens() -> None:
    """Literal radii ignore the palette: Console's square corners missed the FAB, sheets, tags."""
    offenders = []
    for path in _web_sources():
        for value in re.findall(r"border-radius:\s*([^;\"'}]+)", path.read_text(encoding="utf-8")):
            if "calc(" in value:
                continue
            parts = value.replace("!important", "").split()
            literal = [p for p in parts if "var(" not in p and p not in _RADIUS_LITERALS_ALLOWED]
            if literal:
                offenders.append(f"{path.name}: {value.strip()}")
    assert offenders == []


def test_every_z_index_comes_from_the_stacking_scale() -> None:
    """Stacking is one ordered scale, so a new layer is placed by name, not by a guessed number."""
    literals = re.findall(r"z-index:\s*(-?\d+)", CSS)
    assert literals == []


def test_web_spacing_matches_android_spacing() -> None:
    kotlin = (
        Path(__file__).resolve().parents[2]
        / "android/app/src/main/kotlin/app/notesmcp/android/ui/designsystem/tokens/AppDimens.kt"
    ).read_text(encoding="utf-8")
    spacing = kotlin[kotlin.index("object Spacing") :]
    for name in ("xxs", "xs", "sm", "md", "lg", "xl", "xxl", "huge"):
        android = re.search(rf"val {name} = (\d+)\.dp", spacing)
        assert android, name
        assert LIGHT[f"--sp-{name}"] == f"{android.group(1)}px", name


_TOKENS_KT = (
    Path(__file__).resolve().parents[2]
    / "android/app/src/main/kotlin/app/notesmcp/android/ui/designsystem/tokens"
)
_WEIGHT = {"Normal": 400, "Medium": 500, "SemiBold": 600}
# Android role -> web role. Chrome sizes (tab bar, rail, FAB, content width) follow each platform's
# own conventions and are not paired.
_TYPE_PAIRS = {
    "pageTitle": "--type-title",
    "sectionTitle": "--type-heading",
    "dialogTitle": "--type-dialog-title",
    "reading": "--type-read",
    "body": "--type-body",
    "bodyStrong": "--type-body-strong",
    # A chosen tab is 500, as the web's .tab[aria-selected]; 600 put weight on every screen.
    "tabSelected": "--type-body-strong",
    "secondary": "--type-small",
    "caption": "--type-caption",
    "captionLabel": "--type-caption-strong",
    "heading": "--type-heading",
    "subheading": "--type-h2",
    "stat": "--type-figure",
}


def _web_role(token: str) -> tuple[int, int, int]:
    """(weight, size px, line px) of a web type role."""
    value = LIGHT[token]
    for name in re.findall(r"var\((--f[sw]-[\w-]+)\)", value):
        value = value.replace(f"var({name})", LIGHT[name])
    weight, size, line = re.match(r"(\d+) (\d+)px / (\d+)px", value).groups()
    return int(weight), int(size), int(line)


@pytest.mark.parametrize(("android", "web"), list(_TYPE_PAIRS.items()))
def test_android_type_roles_match_the_web(android: str, web: str) -> None:
    kotlin = (_TOKENS_KT / "AppTypography.kt").read_text(encoding="utf-8")
    face = re.search(
        rf"val {android}: TextStyle = face\(faces\.\w+, (\d+)\.sp, (\d+)\.sp, FontWeight\.(\w+)",
        kotlin,
    )
    assert face, android
    size, line, weight = face.groups()
    assert (_WEIGHT[weight], int(size), int(line)) == _web_role(web)


def test_the_phone_title_is_the_page_title() -> None:
    """A phone page title is the 28 px title, as on Android; 24 px sat off the type scale."""
    assert _web_role("--type-title-phone") == _web_role("--type-title")


@pytest.mark.parametrize(
    ("palette", "tokens"), [("GRAPHITE", LIGHT), ("PAPER", PAPER_LIGHT), ("CONSOLE", CONSOLE_LIGHT)]
)
def test_android_radii_match_the_web_palette(palette: str, tokens: dict[str, str]) -> None:
    kotlin = (_TOKENS_KT / "AppDimens.kt").read_text(encoding="utf-8")
    radii = re.search(
        rf"Palette\.{palette} -> RadiusSet\(small = (\d+)\.dp, control = (\d+)\.dp, "
        rf"panel = (\d+)\.dp, sheet = (\d+)\.dp\)",
        kotlin,
    )
    assert radii, palette
    web = [tokens[t] for t in ("--r-sm", "--r-ctl", "--r-panel", "--r-dialog")]
    assert [f"{v}px" for v in radii.groups()] == web


def test_the_stylesheet_keeps_one_format() -> None:
    """Prettier formats ds.css in pre-commit; this catches its shapes if the hook was skipped."""
    one_line_rules = re.findall(r"^[^/\s].*\{ .*; \}$", CSS, re.MULTILINE)
    unspaced_important = re.findall(r"\S!important", CSS)
    unspaced_media = re.findall(r"@media \([a-z-]+:\S", CSS)
    assert (one_line_rules, unspaced_important, unspaced_media) == ([], [], [])
