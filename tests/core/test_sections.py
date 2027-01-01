"""A note's outline, reading some of its sections, and changing one part of it."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.sections import BodyAction, changed_part, edit_text, outline, read_sections

NOTE = (
    "intro\n\n# Plan\n\n- a\n- b\n\n"
    "## **Sub** part\ntext\n\n```\n# not a heading\n```\n\n# Log\nlast\n"
)


def test_the_outline_lists_real_headings_and_the_words_before_them() -> None:
    assert [(s.level, s.heading) for s in outline(NOTE)] == [
        (0, ""), (1, "Plan"), (2, "Sub part"), (1, "Log"),
    ]  # fmt: skip


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"])
def test_sections_are_found_with_any_line_ending(end: str) -> None:
    body = NOTE.replace("\n", end)
    parts = [body[s.start : s.end] for s in outline(body) if s.level < 2]
    assert "".join(parts) == body


def test_an_underlined_heading_keeps_its_line_out_of_the_text() -> None:
    assert edit_text("Title\n=====\nold", "replace", "new", section="title") == (
        "Title\n=====\nnew"
    )


def test_reading_sections_gives_each_part_once_in_note_order() -> None:
    assert read_sections(NOTE, ["log", "sub part", "## Sub Part"]) == (
        "## **Sub** part\ntext\n\n```\n# not a heading\n```\n\n# Log\nlast"
    )
    assert read_sections(NOTE, ["sub part", "plan"]).count("text") == 1


def test_an_unknown_heading_is_refused_naming_the_real_ones() -> None:
    with pytest.raises(ValidationError, match="Plan, Sub part, Log"):
        read_sections(NOTE, ["Nope"])


@pytest.mark.parametrize(
    ("action", "text", "section", "expected"),
    [
        ("append", "- b", None, "- a\n\n# H\nx\n\n- b\n"),
        ("prepend", "top", None, "top\n\n- a\n\n# H\nx\n"),
        ("append", "- b", "", "- a\n- b\n\n# H\nx\n"),
        ("append", "y", "H", "- a\n\n# H\nx\n\ny\n"),
        ("replace", "y", "H", "- a\n\n# H\ny\n"),
        ("replace", "", "H", "- a\n\n# H\n"),
        ("replace", "all", None, "all\n"),
    ],
)
def test_an_edit_changes_one_part_and_keeps_the_rest(
    action: BodyAction, text: str, section: str | None, expected: str
) -> None:
    assert edit_text("- a\n\n# H\nx\n", action, text, section=section) == expected


def test_text_lands_under_an_empty_last_heading() -> None:
    assert edit_text("# H", "append", "x", section="H") == "# H\n\nx"
    assert edit_text("", "append", "x") == "x"


def test_find_replace_wants_one_match_unless_told_to_take_all() -> None:
    assert edit_text("a b", "find_replace", "c", find="b") == "a c"
    assert edit_text("a a", "find_replace", "c", find="a", replace_all=True) == "c c"
    assert edit_text("x\n\n# H\nx", "find_replace", "y", find="x", section="H") == "x\n\n# H\ny"
    with pytest.raises(ValidationError, match="2 times"):
        edit_text("a a", "find_replace", "c", find="a")
    for find in ("z", ""):
        with pytest.raises(ValidationError, match="not in the text"):
            edit_text("a", "find_replace", "c", find=find)


def test_find_belongs_to_find_replace_and_a_heading_must_be_the_only_one() -> None:
    with pytest.raises(ValidationError, match="find_replace"):
        edit_text("a", "append", "c", find="a")
    with pytest.raises(ValidationError, match="find_replace"):
        edit_text("a", "find_replace", "c")
    with pytest.raises(ValidationError, match="2 headings"):
        edit_text("# H\na\n# H\nb", "append", "c", section="H")


@pytest.mark.parametrize(
    ("action", "text", "options", "expected"),
    [
        # The section an edit names, else the smallest one around the change.
        ("append", "- c", {"section": "Log"}, "# Log\nlast\n\n- c"),
        ("append", "### Deep\nx", {"section": "Sub part"}, "## **Sub** part\n"),
        ("append", "more", {}, "# Log\nlast\n\nmore"),
        ("append", "# New\nx", {}, "# New\nx"),
        ("prepend", "top", {}, "top\n\nintro"),
        ("find_replace", "words", {"find": "text"}, "## **Sub** part\nwords"),
        ("find_replace", "", {"find": "last\n"}, "# Log"),
    ],
)
def test_an_edit_answers_the_section_it_changed(
    action: BodyAction, text: str, options: dict[str, str], expected: str
) -> None:
    after = edit_text(NOTE, action, text, **options)  # type: ignore[arg-type]
    shown = changed_part(NOTE, after, options.get("section"), 1000)
    assert shown.startswith(expected) and shown != after
    assert text in shown


def test_a_change_across_sections_answers_the_body() -> None:
    after = edit_text(NOTE, "find_replace", "z", find="t", replace_all=True)
    assert changed_part(NOTE, after, None, 1000) == after


def test_a_long_changed_section_is_cut_around_the_change() -> None:
    before = "# H\n" + "a\n" * 500 + "here\n" + "b\n" * 500
    after = edit_text(before, "find_replace", "there", find="here", section="H")
    shown = changed_part(before, after, "H", 100)
    assert len(shown) <= 100 and "a\nthere\nb" in shown
