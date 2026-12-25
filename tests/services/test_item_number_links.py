"""``#123`` in a note links to item 123; a number no item has (a colour, say) stays text."""

from __future__ import annotations

import pytest

from notesmcp.core.wikilinks import normalize_title
from notesmcp.services.markdown import item_numbers_in, render_markdown


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("see #12 and #7", [7, 12]),
        ("colour #333, page.html#4, &#39; and a1#2", [333]),
        ("no numbers, only #tags", []),
    ],
)
def test_the_numbers_a_body_quotes_are_found(text: str, numbers: list[int]) -> None:
    assert item_numbers_in(text) == numbers


def test_a_known_number_links_to_its_item() -> None:
    html = render_markdown("Blocked by #12.", numbers={12: "01ITEM"})
    assert '<a class="item-ref-link" href="/item/01ITEM">#12</a>.' in html


def test_an_unknown_number_stays_text() -> None:
    assert "<a" not in render_markdown("Background #333", numbers={12: "01ITEM"})


@pytest.mark.parametrize("text", ["`#12`", "```\n#12\n```", "[see #12](https://example.com)"])
def test_code_and_link_text_are_left_alone(text: str) -> None:
    assert "item-ref-link" not in render_markdown(text, numbers={12: "01ITEM"})


def test_a_task_box_is_named_by_its_line_with_the_item_number() -> None:
    html = render_markdown("- [ ] #12", numbers={12: "01ITEM"})
    assert 'aria-label="#12"' in html
    assert '<a class="item-ref-link" href="/item/01ITEM">#12</a>' in html


def test_a_wikilink_whose_title_holds_a_number_still_links_to_its_note() -> None:
    html = render_markdown(
        "See [[Release #12]] and #12.",
        {normalize_title("Release #12"): ["01NOTE"]},
        numbers={12: "01ITEM"},
    )
    assert '<a class="wikilink" href="/item/01NOTE">Release #12</a>' in html
    assert html.count("item-ref-link") == 1
