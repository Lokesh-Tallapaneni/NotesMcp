"""How each backend turns search words into index terms."""

from __future__ import annotations

import pytest

from notesmcp.storage.contract import is_whole_word_only
from notesmcp.storage.postgres.search import ts_query
from notesmcp.storage.sqlite.search import fts_query


@pytest.mark.parametrize(
    ("word", "whole"), [("a", True), ("7", True), ("ab", False), ("会", False), ("é", False)]
)
def test_only_one_ascii_letter_or_digit_is_matched_as_a_whole_word(word: str, whole: bool) -> None:
    assert is_whole_word_only(word) is whole


def test_sqlite_matches_a_lone_letter_exactly_and_longer_words_as_prefixes() -> None:
    assert fts_query([(False, [["pay", "a"]])]) == '("pay"* AND "a")'


def test_postgres_matches_a_lone_letter_exactly_and_longer_words_as_prefixes() -> None:
    sql, params = ts_query([(False, [["pay", "a"]])])
    assert sql == "(notesmcp_search_term(?) && to_tsquery('simple', CAST(? AS text)))"
    assert params == ["pay", "a"]
