"""follow_cursor: one page loop for every provider, with a repeat guard and a page cap."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import AdapterError
from notesmcp.providers.kit import follow_cursor


def _pages(cursors: dict[str | None, str | None]):  # type: ignore[no-untyped-def]
    asked: list[str | None] = []

    async def fetch(cursor: str | None) -> tuple[str, str | None]:
        asked.append(cursor)
        return f"page@{cursor}", cursors[cursor]

    return fetch, asked


async def test_pages_are_yielded_in_order_until_there_is_no_next_cursor() -> None:
    fetch, asked = _pages({None: "a", "a": "b", "b": None})
    pages = [p async for p in follow_cursor(fetch, backend="x", what="items")]
    assert pages == ["page@None", "page@a", "page@b"] and asked == [None, "a", "b"]


async def test_a_cursor_seen_before_stops_with_an_error_naming_the_list() -> None:
    fetch, _ = _pages({None: "a", "a": "b", "b": "a"})
    with pytest.raises(AdapterError, match="items: the next page repeats"):
        _ = [p async for p in follow_cursor(fetch, backend="x", what="items")]


async def test_more_pages_than_the_cap_stop_with_an_error() -> None:
    async def endless(cursor: str | None) -> tuple[int, str]:
        n = int(cursor or 0)
        return n, str(n + 1)

    seen = []
    with pytest.raises(AdapterError, match="items: more than 3 pages"):
        async for page in follow_cursor(endless, backend="x", what="items", max_pages=3):
            seen.append(page)
    assert seen == [0, 1, 2]
