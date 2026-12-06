"""cap_buckets: named buckets cut to a cap for the Today and Review answers."""

from __future__ import annotations

from notesmcp.services.pagination import cap_buckets


def test_buckets_are_cut_to_the_cap_and_say_so() -> None:
    capped = cap_buckets({"a": [1, 2, 3], "b": [4]}, 2)
    assert capped.shown == {"a": [1, 2], "b": [4]}
    assert capped.truncated == {"a": True, "b": False}
    assert capped.totals == {"a": 3, "b": 1}


def test_totals_counted_upstream_decide_truncation() -> None:
    # A bucket the service already cut to 1 row out of 40 is still reported as cut.
    capped = cap_buckets({"a": [1], "b": []}, 5, totals={"a": 40, "b": 0})
    assert capped.shown == {"a": [1], "b": []}
    assert capped.truncated == {"a": True, "b": False}
    assert capped.totals == {"a": 40, "b": 0}
