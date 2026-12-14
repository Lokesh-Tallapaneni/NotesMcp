"""User text reaches LIKE and JSON paths literally; a quote in a JSON key is refused."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from notesmcp.cache._record_sql import _path
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    for n, who in enumerate(["ann_b", "annxb", "100% joe"]):
        await c.upsert_item(
            id=f"I{n}", source="local", external_id=None, title=f"t{n}", is_task=True
        )
        await c.set_assignee(f"I{n}", who)
    yield c
    await c.close()


@pytest.mark.parametrize(
    ("typed", "ids"), [("ann_b", ["I0"]), ("100%", ["I2"]), ("ann", ["I0", "I1"])]
)
async def test_the_assignee_filter_matches_wildcards_literally(
    cache: UnifiedCache, typed: str, ids: list[str]
) -> None:
    rows = await cache.find_item_rows(assignee=typed, limit=10)
    assert sorted(r["id"] for r in rows) == ids


def test_a_record_field_path_refuses_a_quote() -> None:
    assert _path("due") == '$."due"'
    with pytest.raises(ValidationError):
        _path('a"b')
