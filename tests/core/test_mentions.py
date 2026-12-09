"""The neutral @mention token and plain GitHub-style @login mentions."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.mentions import (
    Mention,
    find_mentions,
    find_plain_logins,
    mention_token,
    replace_mentions,
)


def test_find_mentions_reads_name_and_id() -> None:
    text = "hi @[Mira K](person:u1) ok"
    assert find_mentions(text) == [Mention(name="Mira K", person_id="u1", start=3, end=23)]


def test_mention_token_round_trips() -> None:
    token = mention_token("Asha", "a@example.com")
    assert token == "@[Asha](person:a@example.com)"
    assert [(m.name, m.person_id) for m in find_mentions(token)] == [("Asha", "a@example.com")]


@pytest.mark.parametrize(
    "text",
    [
        "`@[Mira](person:u1)`",
        "```\n@[Mira](person:u1)\n```",
        "~~~md\nsee @[Mira](person:u1)\n~~~",
    ],
)
def test_find_mentions_skips_code(text: str) -> None:
    assert find_mentions(text) == []


@pytest.mark.parametrize(
    ("text", "logins", "found"),
    [
        ("ping @octo", {"octo"}, {"octo"}),
        ("mail a@octo.example.com", {"octo"}, set()),
        ("`@octo`", {"octo"}, set()),
        ("```\n@octo\n```", {"octo"}, set()),
        ("@Octo!", {"octo"}, {"octo"}),
        ("(@octo)", {"octo"}, {"octo"}),
        ("@other", {"octo"}, set()),
        ("@octo-cat", {"octo"}, set()),
    ],
)
def test_find_plain_logins(text: str, logins: set[str], found: set[str]) -> None:
    assert find_plain_logins(text, logins) == found


def test_replace_mentions_renders_each() -> None:
    out = replace_mentions("hi @[Mira K](person:u1) and @[Asha](person:u2)", lambda m: "@" + m.name)
    assert out == "hi @Mira K and @Asha"


def test_replace_mentions_leaves_code_alone() -> None:
    text = "`@[Mira](person:u1)` @[Asha](person:u2)"
    assert replace_mentions(text, lambda m: "@" + m.name) == "`@[Mira](person:u1)` @Asha"


def test_local_names_with_spaces_are_person_ids() -> None:
    assert [m.person_id for m in find_mentions(mention_token("Mira K", "Mira K"))] == ["Mira K"]


@pytest.mark.parametrize(("name", "person_id"), [("a]b", "x"), ("Mira", "x)y"), ("", "x")])
def test_mention_token_refuses_what_it_cannot_store(name: str, person_id: str) -> None:
    with pytest.raises(ValidationError):
        mention_token(name, person_id)


def test_parse_mention_operator() -> None:
    from notesmcp.core.search_query import parse_search_query

    parsed = parse_search_query('bug mention:"Mira K"')
    assert (parsed.text, parsed.mention) == ("bug", "Mira K")
    assert parsed.has_filters
