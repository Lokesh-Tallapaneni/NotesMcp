"""Cache methods raise the domain errors, never sqlite3 errors, KeyError or a bare assert."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import NotFoundError, ValidationError
from tests.databases import make_cache


@pytest.fixture
async def cache(tmp_path: Path) -> AsyncIterator[UnifiedCache]:
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def test_a_broken_reference_is_a_validation_error(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError, match=r"^reference: names something that does not exist$"):
        await cache.add_item_tag(item_id="nope", tag_id="nope")


async def test_reconciling_tags_of_an_unknown_item_is_not_found(cache: UnifiedCache) -> None:
    with pytest.raises(NotFoundError, match="unknown item"):
        await cache.reconcile_provider_tags(item_id="nope", tag_ids=set())


@pytest.mark.parametrize(
    "dimensions", [[], ["project", "project"], ["nonsense"]], ids=["none", "twice", "unknown"]
)
async def test_a_bad_grouping_is_a_validation_error(
    cache: UnifiedCache, dimensions: list[str]
) -> None:
    with pytest.raises(ValidationError):
        await cache.count_grouped(dimensions, day_start=datetime.now(UTC), zone="UTC")


async def test_an_item_without_a_source_is_a_validation_error(cache: UnifiedCache) -> None:
    with pytest.raises(ValidationError):
        await cache.upsert_item(id="I1", source="", external_id=None, title="t")


def test_record_writes_hold_no_bare_assert() -> None:
    source = (Path(__file__).parents[2] / "src/notesmcp/cache/_records.py").read_text("utf-8")
    assert "\n        assert " not in source
