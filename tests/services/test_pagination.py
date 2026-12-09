"""cap_buckets: named buckets cut to a cap for the Today and Review answers."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.pagination import cap_buckets, read_bucket_cursor


def _position(bucket: str, row: int) -> tuple[str, str]:
    return f"{row:04d}", str(row)


def _cap(buckets: dict[str, list[int]], cap: int, totals: dict[str, int] | None = None):  # type: ignore[no-untyped-def]
    counts = totals or {name: len(rows) for name, rows in buckets.items()}
    return cap_buckets(buckets, cap, query="q", totals=counts, position=_position)


def test_buckets_are_cut_to_the_cap_and_say_so() -> None:
    capped = _cap({"a": [1, 2, 3], "b": [4]}, 2)
    assert capped.shown == {"a": [1, 2], "b": [4]}
    assert capped.truncated == {"a": True, "b": False}
    assert capped.totals == {"a": 3, "b": 1}


def test_the_totals_are_the_whole_bucket_not_the_page() -> None:
    # A later page holds 2 rows of a bucket of 40, and nothing follows them.
    capped = _cap({"a": [39, 40], "b": []}, 5, totals={"a": 40, "b": 0})
    assert capped.truncated == {"a": False, "b": False}
    assert capped.totals == {"a": 40, "b": 0}


def test_a_cut_bucket_has_a_cursor_that_resumes_after_its_last_row() -> None:
    first = _cap({"a": [1, 2, 3, 4, 5], "b": [6]}, 2)
    assert first.next_cursor["b"] is None
    after = read_bucket_cursor(first.next_cursor["a"], "a", ("a", "b"), "q")
    assert after == ("0002", "2")
    last = _cap({"a": [5]}, 2, totals={"a": 5})
    assert last.truncated == {"a": False} and last.next_cursor == {"a": None}


def test_a_bucket_cursor_only_resumes_its_own_bucket() -> None:
    cursor = _cap({"a": [1, 2], "b": [3, 4]}, 1).next_cursor["a"]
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


def test_a_forged_bucket_cursor_value_is_refused() -> None:
    from notesmcp.services.item_queries import rows_after

    with pytest.raises(ValidationError) as ctx:
        rows_after([], ("not a time", "x"), "due", "asc")
    assert ctx.value.field == "cursor"
