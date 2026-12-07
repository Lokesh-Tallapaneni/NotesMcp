"""cap_buckets: named buckets cut to a cap for the Today and Review answers."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.pagination import cap_buckets, read_bucket_cursor


def test_buckets_are_cut_to_the_cap_and_say_so() -> None:
    capped = cap_buckets({"a": [1, 2, 3], "b": [4]}, 2, query="q")
    assert capped.shown == {"a": [1, 2], "b": [4]}
    assert capped.truncated == {"a": True, "b": False}
    assert capped.totals == {"a": 3, "b": 1}


def test_totals_counted_upstream_decide_truncation() -> None:
    # A bucket the service already cut to 1 row out of 40 is still reported as cut.
    capped = cap_buckets({"a": [1], "b": []}, 5, query="q", totals={"a": 40, "b": 0})
    assert capped.shown == {"a": [1], "b": []}
    assert capped.truncated == {"a": True, "b": False}
    assert capped.totals == {"a": 40, "b": 0}


def test_a_cut_bucket_has_a_cursor_that_resumes_after_its_last_row() -> None:
    first = cap_buckets({"a": [1, 2, 3, 4, 5], "b": [6]}, 2, query="q")
    assert first.next_cursor["b"] is None
    offset = read_bucket_cursor(first.next_cursor["a"], "a", ("a", "b"), "q")
    assert offset == 2
    rest = cap_buckets({"a": [1, 2, 3, 4, 5][offset:]}, 2, query="q", offset=offset)
    assert rest.shown == {"a": [3, 4]} and rest.totals == {"a": 5}
    last = cap_buckets({"a": [5]}, 2, query="q", offset=4)
    assert last.truncated == {"a": False} and last.next_cursor == {"a": None}


def test_a_bucket_cursor_only_resumes_its_own_bucket() -> None:
    cursor = cap_buckets({"a": [1, 2], "b": [3, 4]}, 1, query="q").next_cursor["a"]
    with pytest.raises(ValidationError) as other:
        read_bucket_cursor(cursor, "b", ("a", "b"), "q")
    assert other.value.field == "cursor"
    with pytest.raises(ValidationError) as unnamed:
        read_bucket_cursor(cursor, None, ("a", "b"), "q")
    assert unnamed.value.field == "bucket"


def test_an_unknown_bucket_is_refused() -> None:
    with pytest.raises(ValidationError) as ctx:
        read_bucket_cursor(None, "c", ("a", "b"), "q")
    assert ctx.value.field == "bucket"
