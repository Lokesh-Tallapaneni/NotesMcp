"""A static script nothing loads is dead weight; the auth pages version their stylesheet."""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
STATIC = WEB / "static"


def _everything_that_can_name_a_script() -> str:
    parts = [p.read_text(encoding="utf-8") for p in (WEB / "templates").rglob("*.html")]
    parts += [p.read_text(encoding="utf-8") for p in WEB.rglob("*.py")]
    parts += [p.read_text(encoding="utf-8") for p in STATIC.glob("*.js")]
    return "\n".join(parts)


def test_every_static_script_is_loaded_by_something() -> None:
    text = _everything_that_can_name_a_script()
    unused = [p.name for p in sorted(STATIC.glob("*.js")) if f"/static/{p.name}" not in text]
    assert unused == []


def test_the_sign_in_and_setup_pages_version_the_stylesheet() -> None:
    page = (WEB / "templates" / "authbase.html").read_text(encoding="utf-8")
    assert '/static/ds.css?v={{ asset_v }}"' in page


def test_the_asset_version_is_not_recomputed_for_every_use_in_a_page(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from pathlib import Path

    from notesmcp.web.pages import _render

    stats = 0
    real = Path.stat

    def counting(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal stats
        stats += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(_render, "_memo", None)
    monkeypatch.setattr(Path, "stat", counting)
    _render._asset_version()
    first = stats
    for _ in range(20):
        _render._asset_version()
    assert first > 0 and stats == first, f"{stats - first} extra stats for 20 more uses"


def _root_block() -> str:
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    start = css.index(':root,\n:root[data-theme="light"] {')
    return css[start : css.index("\n}\n", start)]


def test_the_type_scale_lives_in_root_and_ds_css_uses_it() -> None:
    import re

    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    root = _root_block()
    scale = {
        "--fs-caption": "12px",
        "--fs-small": "13px",
        "--fs-body": "14px",
        "--fs-read": "16px",
        "--fs-heading": "20px",
        "--fs-title": "28px",
    }
    missing = [t for t, v in scale.items() if not re.search(rf"{t}:\s*{v}", root)]
    assert missing == [], f"not defined in :root: {missing}"
    literals = re.findall(r"font-size:\s*(12|13|16|20|28)px", css.replace(root, ""))
    assert literals == [], f"{len(literals)} literal font sizes that have a token"


def test_the_shell_has_no_inline_stylesheet() -> None:
    shell = (WEB / "templates" / "shell.html").read_text(encoding="utf-8")
    assert "<style" not in shell, "inline CSS is re-sent with every page and never cached"


def test_dialogs_share_one_box_style_instead_of_repeating_it_inline() -> None:
    inline = [
        p.name
        for p in sorted((WEB / "templates").glob("*.html"))
        for line in p.read_text(encoding="utf-8").splitlines()
        if "<dialog" in line and "padding:20px" in line
    ]
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    assert inline == [] and ".dialog-box {" in css


def test_the_connect_kind_card_is_styled_in_the_stylesheet() -> None:
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    js = (STATIC / "settings.js").read_text(encoding="utf-8")
    assert ".kind-card {" in css
    assert "display:flex;gap:10px;align-items:flex-start;padding:12px;cursor:pointer" not in js


def test_a_page_header_is_written_through_the_macro() -> None:
    templates = WEB / "templates"
    macro = (templates / "_macros.html").read_text(encoding="utf-8")
    assert "macro page_head(" in macro
    literal = [
        p.name
        for p in sorted(templates.glob("*.html"))
        if p.name != "_macros.html"
        and '<header class="page-head">' in p.read_text(encoding="utf-8")
    ]
    assert literal == []


def test_ds_js_does_not_hide_a_missing_script_behind_a_guard() -> None:
    shell = (WEB / "templates" / "shell.html").read_text(encoding="utf-8")
    for script in ("paletteactions.js", "quickadd.js", "itemactions.js"):
        assert f"/static/{script}" in shell, f"the shell must load {script}"
    guards = [
        n
        for n, line in enumerate((STATIC / "ds.js").read_text(encoding="utf-8").splitlines(), 1)
        if "NM.paletteActions ?" in line
    ]
    assert guards == [], f"ds.js guards a script the shell always loads, at {guards}"


def test_no_script_is_larger_than_twelve_hundred_lines() -> None:
    sizes = {
        p.name: len(p.read_text(encoding="utf-8").splitlines()) for p in sorted(STATIC.glob("*.js"))
    }
    assert {n: s for n, s in sizes.items() if s > 1200} == {}


REPEATED_INLINE = (
    "display:flex;gap:8px;justify-content:flex-end;margin-top:16px",
    "display:block;font-size:16px;color:var(--ink)",
    "display:flex;gap:8px;align-items:center",
    "display:flex;gap:8px;flex-wrap:wrap",
    "display:flex;gap:8px",
)


def test_the_repeated_inline_layouts_are_classes() -> None:
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    for selector in (".dialog-actions {", ".empty-title {", ".hstack {", ".hstack.wrap {"):
        assert selector in css, selector
    files = [*STATIC.glob("*.js"), *(WEB / "templates").glob("*.html")]
    left = [
        f"{p.name}: {style}"
        for p in sorted(files)
        for style in REPEATED_INLINE
        if f'style="{style}"' in p.read_text(encoding="utf-8")
    ]
    assert left == []


def test_the_most_repeated_single_declaration_styles_are_helper_classes() -> None:
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    for helper in (".u-pad-16 {", ".u-mb-12 {", ".u-mt-12 {", ".u-clip {", ".u-scroll-x {"):
        assert helper in css, helper
    files = [*STATIC.glob("*.js"), *(WEB / "templates").glob("*.html")]
    repeated = ("padding:16px", "margin:0 0 12px", "margin-top:12px", "overflow:hidden")
    left = [
        f"{p.name}: {style}"
        for p in sorted(files)
        for style in repeated
        if f'style="{style}"' in p.read_text(encoding="utf-8")
    ]
    assert left == []


STATIC_INLINE_STYLE = re.compile(r"\sstyle=\"([^\"'<>{}\+]*)\"")


def test_a_new_plain_inline_style_is_a_class_not_an_attribute() -> None:
    """Plain inline styles are classes; custom properties and computed widths stay inline."""
    found = [
        f"{p.name}: {m.group(1)[:50]}"
        for p in sorted([*STATIC.glob("*.js"), *(WEB / "templates").glob("*.html")])
        for m in STATIC_INLINE_STYLE.finditer(p.read_text(encoding="utf-8"))
        if "--" not in m.group(1)
    ]
    assert found == [], found


def test_only_the_active_picker_option_is_highlighted() -> None:
    js = (STATIC / "bodyeditor.js").read_text(encoding="utf-8")
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    match = re.search(r'class="menu-item\' \+ \(i === picker\.at \? " (s-[0-9a-f]{7})" : ""\)', js)
    assert match, "the highlight class must depend on the active option"
    rule = css[css.index(f".{match.group(1)} {{") :][:120]
    assert "background: var(--selected) !important" in rule


def test_the_loading_skeleton_moves_only_transform() -> None:
    """Animating background-position repaints every frame; motion moves transform and opacity."""
    css = (STATIC / "ds.css").read_text(encoding="utf-8")
    start = css.index("@keyframes sk {")
    block = css[start : css.index("\n}\n", start)]
    props = set(re.findall(r"([a-z-]+)\s*:", block.split("{", 1)[1]))
    assert props <= {"transform", "opacity"}, props
    assert ".skeleton::after" in css
    assert ".skeleton::after {\n    animation: none;" in css, "reduced motion stops the sweep"


def test_the_body_editor_loads_only_on_the_pages_that_use_it() -> None:
    templates = WEB / "templates"
    assert "bodyeditor.js" not in (templates / "shell.html").read_text(encoding="utf-8")
    pages = (
        ("itempage.html", "item.js"),
        ("notespage.html", "notes.js"),
        ("recordspage.html", "comments.js"),
        ("agentspage.html", "agentchats.js"),
    )
    for page, script in pages:
        text = (templates / page).read_text(encoding="utf-8")
        assert text.index("/static/bodyeditor.js") < text.index(f"/static/{script}"), page
    users = sorted(
        p.name for p in STATIC.glob("*.js") if "NM.bodyEditor" in p.read_text(encoding="utf-8")
    )
    assert users == ["agentchats.js", "bodyeditor.js", "comments.js", "item.js", "notes.js"]


def test_no_tag_has_two_class_attributes() -> None:
    """A browser ignores the second ``class``, so the class that was meant to apply is lost."""
    tag = re.compile(r"<[a-zA-Z][^<>]*>")
    doubled = [
        f"{p.name}:{n}: {m.group(0)[:70]}"
        for p in sorted([*STATIC.glob("*.js"), *(WEB / "templates").glob("*.html")])
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        for m in tag.finditer(line)
        if len(re.findall(r"\sclass=", m.group(0))) > 1
    ]
    assert doubled == []


def test_the_sign_in_pages_take_their_styles_from_the_shared_stylesheet() -> None:
    """No style block or style attribute: the sign-in pages look like the rest of the app."""
    base = (WEB / "templates" / "authbase.html").read_text(encoding="utf-8")
    login = (WEB / "templates" / "settings" / "login.html").read_text(encoding="utf-8")
    assert "<style" not in base and "style=" not in login
    assert '/static/reveal.js?v={{ asset_v }}"' in base
