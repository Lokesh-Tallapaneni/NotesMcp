import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.markdown import render_markdown, toggle_task_line


def test_renders_basic_markdown() -> None:
    out = render_markdown("# Hello\n\n- a\n- b")
    assert "<h2>Hello</h2>" in out
    assert "<li>a</li>" in out


def test_body_headings_move_one_level_down_and_stop_at_h6() -> None:
    out = render_markdown("# a\n\n## b\n\n##### c\n\n###### d")
    assert "<h1" not in out
    assert all(f"<h{n}>" in out for n in (2, 3, 6)) and out.count("<h6>") == 2


def test_strips_raw_html() -> None:
    out = render_markdown("<script>alert(1)</script>")
    assert "<script>" not in out


def test_rewrites_internal_item_link() -> None:
    out = render_markdown("see [[item:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/item/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_rewrites_internal_project_link() -> None:
    out = render_markdown("see [[project:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/projects/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_code_block_highlighted() -> None:
    out = render_markdown("```python\nprint(1)\n```")
    assert '<pre class="hl">' in out and out.count("<pre") == 1  # one block, token spans inside


def test_task_checkboxes_are_clickable_and_carry_source_line() -> None:
    html = render_markdown("intro\n\n- [ ] a\n- [x] b")
    assert 'data-task-line="2"' in html
    assert 'data-task-line="3"' in html
    assert "disabled" not in html


def test_a_task_checkbox_is_named_by_its_line() -> None:
    html = render_markdown('- [ ] ship **the** `fix` <now> "q"\n- [x]')
    assert 'aria-label="ship the fix &lt;now&gt; &quot;q&quot;"' in html
    assert 'name="task-0"' in html


def test_code_block_task_syntax_gets_no_checkbox() -> None:
    assert "data-task-line" not in render_markdown("```\n- [ ] code\n```")


@pytest.mark.parametrize(
    ("line", "checked", "expected"),
    [
        (2, True, "intro\n\n- [x] a\n  1. [X] b"),
        (3, False, "intro\n\n- [ ] a\n  1. [ ] b"),
    ],
)
def test_toggle_task_line_rewrites_only_that_line(line: int, checked: bool, expected: str) -> None:
    body = "intro\n\n- [ ] a\n  1. [X] b"
    assert toggle_task_line(body, line, checked) == expected


@pytest.mark.parametrize("line", [0, 99])
def test_toggle_task_line_rejects_non_task_or_out_of_range(line: int) -> None:
    with pytest.raises(ValidationError):
        toggle_task_line("plain\n- [ ] a", line, True)


def test_a_task_inside_a_quote_can_be_ticked() -> None:
    body = "> - [ ] quoted\n> - [x] done one"
    assert toggle_task_line(body, 0, True) == "> - [x] quoted\n> - [x] done one"
    assert toggle_task_line(body, 1, False) == "> - [ ] quoted\n> - [ ] done one"


@pytest.mark.parametrize(
    "body",
    [
        "```\n- [ ] in a fence\n```",
        "    - [ ] indented code",
        "text\n\n    - [ ] indented code",
    ],
)
def test_a_checkbox_shaped_line_in_code_is_never_rewritten(body: str) -> None:
    line = next(i for i, text in enumerate(body.split("\n")) if "[ ]" in text)
    with pytest.raises(ValidationError):
        toggle_task_line(body, line, True)


def test_every_checkbox_the_page_offers_can_be_ticked() -> None:
    from notesmcp.services.markdown import task_lines

    body = "intro\n\n- [ ] a\n  1. [x] b\n\n> - [ ] c\n\n```\n- [ ] code\n```"
    offered = {int(n) for n in re.findall(r'data-task-line="(\d+)"', render_markdown(body))}
    assert offered == task_lines(body)
    for line in offered:
        toggle_task_line(body, line, True)


def test_a_bare_web_address_becomes_a_link() -> None:
    out = render_markdown("See https://example.com/runbooks/api and www.example.org today.")
    assert '<a href="https://example.com/runbooks/api"' in out
    assert 'href="http://www.example.org"' in out


def test_an_off_site_link_opens_in_a_new_tab_without_our_window() -> None:
    out = render_markdown("[dashboard](https://grafana.example.com/d/1) and //cdn.example.com/x")
    assert 'href="https://grafana.example.com/d/1" target="_blank" rel="noopener noreferrer"' in out


@pytest.mark.parametrize(
    "body",
    ["[item](/item/01ABCDEFGHIJKLMNOPQRSTUVWX)", "[mail](mailto:a@example.com)", "[x](#top)"],
)
def test_in_app_and_mail_links_stay_in_the_same_tab(body: str) -> None:
    assert "target=" not in render_markdown(body)


def test_an_off_site_image_is_shown_through_the_servers_guarded_proxy() -> None:
    out = render_markdown("![architecture diagram](https://placehold.co/600x200.png?a=1&b=2)")
    assert 'src="/api/v1/media?url=https%3A%2F%2Fplacehold.co%2F600x200.png%3Fa%3D1%26b%3D2"' in out
    assert 'alt="architecture diagram"' in out and 'referrerpolicy="no-referrer"' in out
    # the picture links to the original, which opens in a new tab with no referrer
    assert '<a class="remote-image" href="https://placehold.co/600x200.png?a=1&amp;b=2"' in out
    assert 'rel="noopener noreferrer"' in out


def test_a_protocol_relative_image_stays_a_link() -> None:
    out = render_markdown("![y](//cdn.example.test/b.png)")
    assert "<img" not in out and 'class="ext-image"' in out and "Image: y</a>" in out


def test_an_inline_image_still_shows_and_loads_lazily() -> None:
    out = render_markdown("![dot](data:image/png;base64,iVBORw0KGgo=)")
    assert '<img src="data:image/png;base64,iVBORw0KGgo=" alt="dot" loading="lazy"' in out


def test_footnotes_render_as_footnotes_not_as_a_link_to_their_text() -> None:
    out = render_markdown("Claim[^1].\n\n[^1]: The source.")
    assert 'class="footnote-ref"' in out and 'class="footnotes"' in out
    assert 'href="The' not in out


def test_strikethrough_renders() -> None:
    assert "<s>gone</s>" in render_markdown("~~gone~~")


# Every probe from the sanitiser audit; none may produce markup that runs script.
_HOSTILE = [
    "<script>window.x=1</script>",
    '<img src=x onerror="window.x=2">',
    '<iframe src="https://example.com"></iframe>',
    "<style>body{display:none}</style>",
    "<svg><script>window.x=3</script></svg>",
    "<svg onload=alert(1)>",
    '<a href="javascript:alert(1)">x</a>',
    "[x](javascript:alert(1))",
    "[x](JaVaScRiPt:alert(1))",
    "[x](  javascript:alert(1))",
    "[x](java\tscript:alert(1))",
    "[x](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)",
    "[x](vbscript:msgbox(1))",
    "[x](file:///etc/passwd)",
    "![x](javascript:alert(1))",
    "![x](data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9YWxlcnQoMSk+)",
    "<javascript:alert(1)>",
    'javascript:alert(1) and https://ok.example.com/"onmouseover="alert(1)',
    '[x](https://ok.example.com "t\\" onmouseover=alert(1)")',
    "[[<img src=x onerror=alert(1)>]]",
    '[[a" onclick="alert(1)]]',
    '```js" onload="alert(1)\ncode\n```',
    "```<img src=x onerror=alert(1)>\ncode\n```",
    "x[^1]\n\n[^1]: <img src=x onerror=alert(1)>",
    "[x]: javascript:alert(1)\n\n[link][x]",
]
_BAD_TAGS = {"script", "iframe", "style", "svg", "object", "embed", "link", "meta", "base", "form"}
_BAD_URL = re.compile(r"^\s*(javascript|vbscript|data:text|data:image/svg|file):", re.I)


class _Markup(HTMLParser):
    """Collects what a browser would treat as real elements and attributes."""

    def __init__(self) -> None:
        super().__init__()
        self.problems: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _BAD_TAGS:
            self.problems.append(tag)
        for name, value in attrs:
            if name.startswith("on"):
                self.problems.append(f"{tag}[{name}]")
            if name in {"href", "src"} and _BAD_URL.match(unquote(value or "")):
                self.problems.append(f"{tag}[{name}={value}]")


@pytest.mark.parametrize("body", _HOSTILE)
def test_hostile_markup_never_reaches_the_page_as_markup(body: str) -> None:
    for wikilinks in (None, {}):
        parser = _Markup()
        parser.feed(render_markdown(body, wikilinks))
        assert parser.problems == []


_WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"


def test_every_rendered_body_uses_the_one_prose_style() -> None:
    assert 'id="body-view" class="body md"' in (_WEB / "templates" / "itempage.html").read_text(
        encoding="utf-8"
    )
    notes = (_WEB / "static" / "notes.js").read_text(encoding="utf-8")
    line = next(text for text in notes.splitlines() if "rendered_body" in text)
    assert 'class="body md"' in line


def test_the_prose_style_keeps_long_words_and_wide_tables_inside_the_column() -> None:
    css = (_WEB / "static" / "ds.css").read_text(encoding="utf-8")
    md = re.search(r"\n\.md \{([^}]*)\}", css)
    table = re.search(r"\n\.md table \{([^}]*)\}", css)
    assert md and "overflow-wrap: anywhere" in md.group(1)
    assert table and "overflow-x: auto" in table.group(1)


def test_an_unmatched_wiki_link_is_styled_as_the_element_the_renderer_draws() -> None:
    out = render_markdown("see [[No such page]]", {})
    assert '<span class="wikilink unresolved"' in out
    css = (_WEB / "static" / "ds.css").read_text(encoding="utf-8")
    rule = re.search(r"\n\.md \.wikilink\.unresolved \{([^}]*)\}", css)
    assert rule and "dashed" in rule.group(1) and "var(--wait)" in rule.group(1)


def test_the_page_policy_still_loads_images_only_from_this_server() -> None:
    """Remote pictures reach the page through /api/v1/media, so the policy needs no third party."""
    from pathlib import Path

    app = (Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "app.py").read_text(
        encoding="utf-8"
    )
    assert "\"img-src 'self' data:\"" in app


def test_an_attachment_can_be_embedded_and_linked_by_id() -> None:
    out = render_markdown(
        "![shot](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12) "
        "[spec](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)"
    )
    assert 'src="/api/v1/attachments/01ABCDEFGHJKMNPQRSTVWXYZ12/file"' in out
    assert (
        'class="file-link"' in out
        and 'href="/api/v1/attachments/01ABCDEFGHJKMNPQRSTVWXYZ12/file"' in out
    )


@pytest.mark.parametrize(
    "ref", ["attachment:../../etc/passwd", "attachment:a b", "attachment:x", "attachment:%2e%2e"]
)
def test_a_malformed_attachment_reference_is_never_rewritten(ref: str) -> None:
    out = render_markdown(f"![x]({ref}) [y]({ref})")
    assert "/api/v1/attachments/" not in out


def test_a_malformed_attachment_image_is_a_label_not_a_broken_picture() -> None:
    out = render_markdown("![att](attachment:NOPE)")
    assert "<img" not in out and "Image: att" in out


def test_an_attachment_image_that_fails_to_load_can_become_a_link() -> None:
    """Wrapped like a remote picture, so ds.js swaps a missing file for a link (A-B9)."""
    out = render_markdown("![shot](attachment:01ABCDEFGHJKMNPQRSTVWXYZ12)")
    url = "/api/v1/attachments/01ABCDEFGHJKMNPQRSTVWXYZ12/file"
    assert f'<a class="remote-image" href="{url}"' in out and f'<img src="{url}"' in out


REF = "[[item:01ABCDEFGHIJKLMNOPQRSTUVWX]]"


@pytest.mark.parametrize(
    "body",
    [f"`{REF}`", f"```\n{REF}\n```", f"    {REF}"],
    ids=["code span", "fenced block", "indented block"],
)
def test_an_item_reference_inside_code_stays_as_written(body: str) -> None:
    out = render_markdown(body)
    assert REF in out
    assert "/item/" not in out


def test_an_item_reference_inside_link_text_is_not_nested() -> None:
    out = render_markdown(f"[see {REF}](https://example.com)")
    assert out.count("<a ") == 1


def test_a_task_line_mentioning_an_item_is_still_a_task() -> None:
    from notesmcp.services.markdown import task_lines

    assert task_lines(f"- [ ] call about {REF}\n- [x] done") == frozenset({0, 1})


def test_a_wikilink_inside_link_text_stays_text() -> None:
    """[see [[Foo]]](https://x.org) rendered a link inside a link: the wikilink expander was a
    copy of _link_matches without its link-text guard (S2-03)."""
    item = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    out = render_markdown("[see [[Foo]]](https://x.org) and [[Foo]]", {"foo": [item]})
    assert out.count("<a ") == 2, out
    assert ">see [[Foo]]</a>" in out
    assert out.count(f"/item/{item}") == 1
