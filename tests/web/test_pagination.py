"""paged_window: the slice plus the truncation fields every paged response reports."""

from __future__ import annotations

import pytest

from notesmcp.services.pagination import paged_window


def test_a_window_inside_the_list_is_truncated_with_a_next_offset() -> None:
    page = paged_window(list(range(10)), 0, 4)
    assert page.window == [0, 1, 2, 3]
    assert page.truncated is True and page.next_offset == 4 and page.total == 10


def test_the_last_window_is_not_truncated_and_has_no_next_offset() -> None:
    page = paged_window(list(range(10)), 8, 4)
    assert page.window == [8, 9] and page.truncated is False
    assert page.next_offset is None and page.total == 10


def test_a_window_ending_exactly_at_the_end_is_not_truncated() -> None:
    page = paged_window(list(range(4)), 0, 4)
    assert page.truncated is False and page.next_offset is None


def test_an_offset_past_the_end_is_empty() -> None:
    page = paged_window(list(range(3)), 50, 4)
    assert page.window == [] and page.truncated is False and page.total == 3


def test_an_empty_list_has_an_empty_page() -> None:
    page = paged_window([], 0, 10)
    assert (page.window, page.truncated, page.next_offset, page.total) == ([], False, None, 0)


@pytest.mark.parametrize("size", [1, 2, 5, 9, 10, 11])
def test_walking_next_offsets_visits_every_row_once(size: int) -> None:
    rows = list(range(10))
    seen: list[int] = []
    offset: int | None = 0
    while offset is not None:
        page = paged_window(rows, offset, size)
        seen.extend(page.window)
        offset = page.next_offset
    assert seen == rows
