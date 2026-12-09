"""A stored @mention renders as a chip; in code it stays as written."""

from __future__ import annotations

from notesmcp.services.markdown import render_markdown


def test_markdown_renders_token_as_mention_span() -> None:
    html = render_markdown("ask @[Mira K](person:Mira K) today")
    assert '<span class="mention" data-person="Mira K">@Mira K</span>' in html
    assert "person:" not in html.replace('data-person="Mira K"', "")


def test_markdown_leaves_token_in_code_alone() -> None:
    html = render_markdown("`@[Mira](person:u1)`")
    assert "<code>@[Mira](person:u1)</code>" in html
    assert "mention" not in html


def test_markdown_escapes_names() -> None:
    html = render_markdown("@[<b>x</b>](person:u1)")
    assert "<b>" not in html
    assert "@&lt;b&gt;x&lt;/b&gt;" in html


def test_task_lines_unchanged_by_mentions() -> None:
    html = render_markdown("- [ ] call @[Mira](person:Mira)\n- [x] done")
    assert 'data-task-line="0"' in html
    assert 'data-task-line="1"' in html


def test_a_marker_character_in_the_text_is_plain_text() -> None:
    # The private-use characters that stand in for chips while parsing may appear in any body.
    html = render_markdown("odd \ue0005\ue001 and \ue0000\ue001 then @[Ana](person:u1)")
    assert html.count('class="mention"') == 1
    assert "\ue0005\ue001" in html


def test_a_token_in_an_indented_code_block_stays_as_written() -> None:
    html = render_markdown("text\n\n    @[Ana](person:u1)\n")
    assert "@[Ana](person:u1)" in html
    assert "\ue000" not in html
