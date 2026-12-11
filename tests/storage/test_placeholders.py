"""``to_pyformat`` turns the cache's ``?`` / ``:name`` SQL into psycopg's ``%s`` / ``%(name)s``."""

from __future__ import annotations

import pytest

from notesmcp.storage.portable import to_pyformat


def test_markers_outside_literals_and_comments_are_rewritten() -> None:
    assert to_pyformat("SELECT ? WHERE b LIKE '%@%' -- ?") == "SELECT %s WHERE b LIKE '%%@%%' -- ?"
    assert to_pyformat("SELECT :a WHERE z = :zone -- :x") == "SELECT %(a)s WHERE z = %(zone)s -- :x"


@pytest.mark.parametrize(
    "sql",
    ["SELECT 'a?b'", 'SELECT "q?" FROM t', "SELECT x::text FROM t", "SELECT 1 /* :no ? */"],
)
def test_literals_identifiers_casts_and_block_comments_are_untouched(sql: str) -> None:
    assert to_pyformat(sql) == sql


def test_a_percent_outside_a_literal_is_escaped() -> None:
    assert to_pyformat("SELECT 7 % 2") == "SELECT 7 %% 2"


def test_mixing_positional_and_named_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="mixes"):
        to_pyformat("SELECT ? WHERE a = :zone")
