from notesmcp.web.markdown import render_markdown


def test_renders_basic_markdown() -> None:
    out = render_markdown("# Hello\n\n- a\n- b")
    assert "<h1>Hello</h1>" in out
    assert "<li>a</li>" in out


def test_strips_raw_html() -> None:
    out = render_markdown("<script>alert(1)</script>")
    assert "<script>" not in out


def test_rewrites_internal_item_link() -> None:
    out = render_markdown("see [[item:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/item/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_rewrites_internal_project_link() -> None:
    out = render_markdown("see [[project:01ABCDEFGHIJKLMNOPQRSTUVWX]]")
    assert "/project/01ABCDEFGHIJKLMNOPQRSTUVWX" in out


def test_code_block_highlighted() -> None:
    out = render_markdown("```python\nprint(1)\n```")
    assert "highlight" in out  # pygments adds .highlight wrapper
