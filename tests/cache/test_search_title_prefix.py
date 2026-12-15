"""Type-ahead: a partial word finds titles even when the stemmed index cannot match its prefix."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta, timezone

import pytest
import pytest_asyncio

from notesmcp.cache.unified import UnifiedCache
from tests.databases import ON_POSTGRES, make_cache


@pytest_asyncio.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "t.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _add(
    cache: UnifiedCache, id_: str, title: str, body: str = "", *, archived: bool = False
):
    now = datetime.now(UTC)
    await cache.upsert_item(
        id=id_,
        source="local",
        external_id=None,
        title=title,
        body=body,
        is_task=False,
        done=False,
        created_at=now,
        updated_at=now,
        archived=archived,
    )


async def _ids(cache: UnifiedCache, text: str, **kw) -> list[str]:  # type: ignore[no-untyped-def]
    return [r["id"] for r in await cache.search_item_rows(text, **kw)]


async def test_a_partial_word_whose_stem_differs_finds_the_title(cache: UnifiedCache) -> None:
    await _add(cache, "p1", "Payments API contract")
    await _add(cache, "c1", "City planning")
    assert await _ids(cache, "pay") == ["p1"]
    assert await _ids(cache, "cit") == ["c1"]


async def test_full_words_still_rank_by_the_index(cache: UnifiedCache) -> None:
    await _add(cache, "a", "grocery run", body="payments mentioned once")
    await _add(cache, "b", "Payments framework")
    assert (await _ids(cache, "payments"))[:2] == ["b", "a"]


async def test_index_hits_come_first_and_are_not_repeated(cache: UnifiedCache) -> None:
    await _add(cache, "idx", "Payment plan")
    await _add(cache, "sub", "Prepayment notes")
    ids = await _ids(cache, "payment")
    assert ids[0] == "idx" and ids.count("idx") == 1


async def test_a_title_match_gets_a_highlighted_snippet(cache: UnifiedCache) -> None:
    await _add(cache, "p1", "Payments API contract")
    ((row, snippet),) = await cache.search_items_with_snippets("pay")
    # SQLite marks the typed prefix (from the title fallback); Postgres's index marks the word.
    marked = "[Payments] API contract" if ON_POSTGRES else "[Pay]ments API contract"
    assert row["id"] == "p1" and snippet == marked


async def test_no_match_returns_nothing(cache: UnifiedCache) -> None:
    await _add(cache, "p1", "Payments API contract")
    assert await _ids(cache, "zzzz") == []


async def test_archived_items_are_never_suggested(cache: UnifiedCache) -> None:
    await _add(cache, "gone", "Payments archive", archived=True)
    assert await _ids(cache, "pay") == []


async def test_wildcard_characters_in_the_text_are_literal(cache: UnifiedCache) -> None:
    await _add(cache, "pct", "100% done")
    await _add(cache, "other", "1000 things")
    assert "pct" in await _ids(cache, "100%")
    assert await _ids(cache, "_") == []


async def test_a_failed_index_query_never_logs_the_search_text(
    cache: UnifiedCache, caplog: pytest.LogCaptureFixture
) -> None:
    await _add(cache, "p1", "Private diagnosis notes")
    async with cache.connect() as conn:
        await conn.execute("DROP TABLE items_search")
    with caplog.at_level(logging.DEBUG, logger="notesmcp.cache._search"):
        assert await _ids(cache, "diagnosis") == ["p1"]
    (record,) = [r for r in caplog.records if r.getMessage() == "fts_query_failed_falling_back"]
    assert "diagnosis" not in repr(record.__dict__)
    assert record.__dict__["q_len"] == len("diagnosis")


async def test_later_pages_do_not_repeat_title_matches(cache: UnifiedCache) -> None:
    for n in range(3):
        await _add(cache, f"p{n}", f"Payments {n}")
    first = await _ids(cache, "pay", limit=2)
    assert len(first) == 2
    # Page two never repeats page one; SQLite's index cannot match the prefix at all, so the
    # titles appended to page one are all it finds, while Postgres's index pages on to "p2".
    later = await _ids(cache, "pay", limit=2, offset=2)
    assert not set(later) & set(first)
    assert later == (["p2"] if ON_POSTGRES else [])


async def _sorted(cache: UnifiedCache, text: str, **kw) -> list[str]:  # type: ignore[no-untyped-def]
    return [r["id"] for r, _ in await cache.search_items_with_snippets(text, **kw)]


def _at(day: int, hour: int = 0, offset: timedelta = timedelta(0)) -> datetime:
    return datetime(2026, 12, day, hour, tzinfo=timezone(offset))


async def _add_dated(
    cache: UnifiedCache, id_: str, title: str, *, due: datetime | None, updated: datetime
) -> None:
    await cache.upsert_item(
        id=id_, source="local", external_id=None, title=title, body="", is_task=True,
        done=False, created_at=updated, updated_at=updated, due_at=due,
    )  # fmt: skip


async def test_due_order_compares_instants_not_the_stored_offsets(cache: UnifiedCache) -> None:
    # 10:00 at +05:30 is 04:30 UTC: earlier than 08:00 UTC, though its text sorts later.
    india = _at(20, 10, timedelta(hours=5, minutes=30))
    await _add_dated(cache, "late", "invoice late", due=_at(20, 8), updated=_at(1))
    await _add_dated(cache, "early", "invoice early", due=india, updated=_at(1))
    # A full page comes straight from SQL, with no merge in Python.
    assert await _sorted(cache, "invoice", sort="due", limit=2) == ["early", "late"]


async def test_title_matches_are_picked_in_the_requested_order(cache: UnifiedCache) -> None:
    # Due order A, B, C, D; updated order D, C, B, A. Only the title fallback matches "pay".
    for n, name in enumerate("ABCD"):
        await _add_dated(cache, name, f"payment {name}", due=_at(10 + n), updated=_at(1, 17 + n))
    assert await _sorted(cache, "pay", sort="due", limit=2) == ["A", "B"]


@pytest.mark.parametrize("sort", ["updated", "due"])
async def test_sorted_pages_of_index_and_title_hits_form_one_sequence(
    cache: UnifiedCache, sort: str
) -> None:
    await _add_dated(cache, "pay", "pay", due=_at(30), updated=_at(1))
    await _add_dated(cache, "payment", "payment", due=_at(10), updated=_at(2))
    await _add_dated(cache, "payments", "payments", due=_at(20), updated=_at(3))
    pages = [await _sorted(cache, "pay", sort=sort, limit=2, offset=o) for o in (0, 2)]
    every = await _sorted(cache, "pay", sort=sort, limit=10)
    assert [*pages[0], *pages[1]] == every
    assert sorted(every) == ["pay", "payment", "payments"]
