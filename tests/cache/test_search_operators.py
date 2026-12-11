"""Upper-case OR, AND and NOT in a search; one with nothing to join is not a word to find."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import pytest
import pytest_asyncio

from notesmcp.cache.unified import UnifiedCache
from tests.databases import make_cache

TITLES = {
    "a": "Quarterly report",
    "b": "Report draft",
    "c": "Review notes",
    "d": "Quarterly review",
    "e": "Export ledger",
}


@pytest_asyncio.fixture
async def cache(tmp_path) -> AsyncIterator[UnifiedCache]:  # type: ignore[no-untyped-def]
    c = make_cache(str(tmp_path / "t.db"))
    await c.open()
    await c.migrate()
    now = datetime.now(UTC)
    for id_, title in TITLES.items():
        await c.upsert_item(
            id=id_,
            source="local",
            external_id=None,
            title=title,
            body="",
            is_task=False,
            done=False,
            created_at=now,
            updated_at=now,
        )
    yield c
    await c.close()


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("report", {"a", "b"}),
        ("report OR", {"a", "b"}),
        ("OR report", {"a", "b"}),
        ("report AND", {"a", "b"}),
        ("report NOT", {"a", "b"}),
        ("report OR review", {"a", "b", "c", "d"}),
        ("quarterly report OR review", {"a", "d"}),
        ("quarterly AND report", {"a"}),
        ("report NOT draft", {"a"}),
        ("review NOT quarterly OR notes", set()),
    ],
)
async def test_operators_join_words_and_a_dangling_one_is_dropped(
    cache: UnifiedCache, text: str, found: set[str]
) -> None:
    hits = await cache.search_item_rows(text, limit=50)
    assert {str(row["id"]) for row in hits} == found


async def test_lower_case_or_is_an_ordinary_word(cache: UnifiedCache) -> None:
    assert await cache.search_item_rows("report or", limit=50) == []
