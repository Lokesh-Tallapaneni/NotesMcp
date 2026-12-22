"""The paging helpers every list uses (R3): windows, cursors bound to their query, keyset pages."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.services.pagination import (
    after_cursor,
    clip_limit,
    keyset_page,
    offset_cursor,
    paged_window,
    query_fingerprint,
    read_after_id,
    read_offset_cursor,
)

QUERY = query_fingerprint("rows")


def test_a_window_inside_the_list_has_a_next_cursor_and_the_total() -> None:
    page = paged_window(list(range(10)), None, 4, QUERY)
    assert page.window == [0, 1, 2, 3] and page.total == 10 and page.limit == 4
    assert read_offset_cursor(page.next_cursor, QUERY) == 4


def test_the_last_window_has_no_next_cursor() -> None:
    page = paged_window(list(range(10)), offset_cursor(8, QUERY), 4, QUERY)
    assert page.window == [8, 9] and page.next_cursor is None


def test_a_window_ending_exactly_at_the_end_has_no_next_cursor() -> None:
    assert paged_window(list(range(4)), None, 4, QUERY).next_cursor is None


def test_an_empty_list_has_an_empty_last_page() -> None:
    page = paged_window([], None, 10, QUERY)
    assert (page.window, page.next_cursor, page.total) == ([], None, 0)


@pytest.mark.parametrize("size", [1, 2, 5, 9, 10, 11])
def test_walking_next_cursors_visits_every_row_once(size: int) -> None:
    rows = list(range(10))
    seen: list[int] = []
    cursor: str | None = None
    while True:
        page = paged_window(rows, cursor, size, QUERY)
        seen.extend(page.window)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert seen == rows


def test_an_offset_page_knows_more_from_one_extra_row_without_a_total() -> None:
    page = paged_window(list(range(5)), None, 4, QUERY, with_total=False)
    assert page.window == [0, 1, 2, 3] and page.next_cursor is not None and page.total is None


def test_a_cursor_from_other_filters_is_refused() -> None:
    other = offset_cursor(4, query_fingerprint("rows", "done=true"))
    with pytest.raises(ValidationError, match="another list or other filters"):
        read_offset_cursor(other, QUERY)


@pytest.mark.parametrize("cursor", ["", "nonsense", "bm90IGpzb24", after_cursor(3, QUERY)])
def test_a_malformed_or_wrong_kind_cursor_is_refused(cursor: str) -> None:
    with pytest.raises(ValidationError, match="cursor"):
        read_offset_cursor(cursor, QUERY)


def test_a_negative_offset_in_a_cursor_is_refused() -> None:
    with pytest.raises(ValidationError):
        read_offset_cursor(offset_cursor(-1, QUERY), QUERY)


def test_a_keyset_page_resumes_after_the_last_key() -> None:
    rows = [{"id": 9}, {"id": 8}, {"id": 7}]
    page = keyset_page(rows, 2, QUERY, lambda r: r["id"])
    assert page.window == rows[:2] and read_after_id(page.next_cursor, QUERY) == 8


def test_a_short_keyset_page_is_the_last() -> None:
    assert keyset_page([{"id": 1}], 2, QUERY, lambda r: r["id"]).next_cursor is None


def test_an_id_cursor_holding_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        read_after_id(after_cursor("x", QUERY), QUERY)


@pytest.mark.parametrize(("asked", "used"), [(1, 1), (50, 50), (10_000, 500)])
def test_a_limit_above_the_cap_is_clamped(asked: int, used: int) -> None:
    assert clip_limit(asked, 500) == used


@pytest.mark.parametrize("asked", [0, -3])
def test_a_limit_below_one_is_refused(asked: int) -> None:
    with pytest.raises(ValidationError, match="at least 1"):
        clip_limit(asked)
