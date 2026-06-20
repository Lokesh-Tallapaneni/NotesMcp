"""Regression tests for the HTML→markdown converter Azure descriptions go through."""

from __future__ import annotations

from notesmcp.sources._html import html_to_markdown


def test_empty_input_returns_empty() -> None:
    assert html_to_markdown("") == ""


def test_paragraphs_get_blank_line_separated() -> None:
    out = html_to_markdown("<p>One</p><p>Two</p>")
    assert out == "One\n\nTwo"


def test_inline_formatting() -> None:
    out = html_to_markdown("<p>This is <strong>bold</strong> and <em>italic</em>.</p>")
    assert out == "This is **bold** and *italic*."


def test_headings() -> None:
    out = html_to_markdown("<h1>Title</h1><h3>Sub</h3>")
    assert "# Title" in out
    assert "### Sub" in out


def test_links() -> None:
    out = html_to_markdown('<p>See <a href="https://example.com">here</a>.</p>')
    assert "[here](https://example.com)" in out


def test_images_emit_markdown() -> None:
    out = html_to_markdown('<p><img src="foo.png" alt="A pic" /></p>')
    assert "![A pic](foo.png)" in out


def test_image_resolver_rewrites_url() -> None:
    def resolver(src: str, alt: str) -> tuple[str, str]:
        return f"/proxy/{src}", alt or "rewritten"

    out = html_to_markdown('<img src="foo" alt="" />', image_resolver=resolver)
    assert out == "![rewritten](/proxy/foo)"


def test_link_resolver_rewrites_href() -> None:
    out = html_to_markdown(
        '<a href="bad://x">click</a>',
        link_resolver=lambda h: "safe://x",
    )
    assert "(safe://x)" in out


def test_unordered_list() -> None:
    out = html_to_markdown("<ul><li>One</li><li>Two</li></ul>")
    lines = [line for line in out.splitlines() if line.strip()]
    assert lines == ["- One", "- Two"]


def test_ordered_list() -> None:
    out = html_to_markdown("<ol><li>One</li><li>Two</li><li>Three</li></ol>")
    lines = [line for line in out.splitlines() if line.strip()]
    assert lines == ["1. One", "2. Two", "3. Three"]


def test_list_item_with_nested_div_wrapping_keeps_prefix_attached() -> None:
    # Azure DevOps wraps every <li> content in <div><p>. The pre-fix converter
    # split the prefix onto its own line ("1.\n\nSource Code Retrieval").
    out = html_to_markdown(
        "<ol>"
        "<li><div><p><strong>Source Code Retrieval</strong></p></div></li>"
        "<li><div><p>Run the tests</p></div></li>"
        "</ol>"
    )
    assert "1. **Source Code Retrieval**" in out
    assert "2. Run the tests" in out
    # And that the prefix isn't orphaned anywhere.
    assert "1.\n\n" not in out
    assert "2.\n\n" not in out


def test_script_and_style_content_dropped() -> None:
    out = html_to_markdown(
        "<p>Visible</p>"
        "<script>alert('xss');</script>"
        "<style>body{color:red}</style>"
        "<p>Also visible</p>"
    )
    assert "alert" not in out
    assert "color:red" not in out
    assert "Visible" in out
    assert "Also visible" in out


def test_unknown_tags_pass_through_inner_text() -> None:
    out = html_to_markdown("<p>Hello <span>world</span>!</p>")
    assert "Hello world!" in out


def test_br_is_a_soft_break() -> None:
    out = html_to_markdown("<p>Line one<br>Line two</p>")
    assert out == "Line one\nLine two"


def test_code_inline_and_block() -> None:
    out = html_to_markdown("<p>Run <code>uv sync</code> then go.</p>")
    assert "`uv sync`" in out
    block = html_to_markdown("<pre>uv build\nuv publish</pre>")
    assert "```" in block
    assert "uv build" in block


def test_blockquote() -> None:
    out = html_to_markdown("<blockquote>Quote me.</blockquote>")
    assert out.startswith("> ")
    assert "Quote me." in out
