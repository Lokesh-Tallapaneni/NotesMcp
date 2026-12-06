"""The unified cache stays split along its seams (scalable-architecture §13)."""

from __future__ import annotations

from pathlib import Path

import pytest

CACHE = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "cache"


@pytest.mark.parametrize(
    "name",
    [
        "unified",
        "_aggregates",
        "_catalog",
        "_changes",
        "_idempotency",
        "_item_rows",
        "_relationships",
        "_search",
    ],
)
def test_each_cache_component_stays_under_the_size_budget(name: str) -> None:
    lines = (CACHE / f"{name}.py").read_text(encoding="utf-8").count("\n")
    assert lines < 450, f"{name}.py has {lines} lines; split it along its seam"


def test_unified_cache_composes_every_component() -> None:
    from notesmcp.cache._aggregates import AggregatesMixin
    from notesmcp.cache._catalog import CatalogMixin
    from notesmcp.cache._changes import ChangesMixin
    from notesmcp.cache._idempotency import IdempotencyMixin
    from notesmcp.cache._item_rows import ItemRowsMixin
    from notesmcp.cache._relationships import RelationshipsMixin
    from notesmcp.cache._search import SearchMixin
    from notesmcp.cache.unified import UnifiedCache

    for mixin in (
        AggregatesMixin,
        CatalogMixin,
        ChangesMixin,
        IdempotencyMixin,
        ItemRowsMixin,
        RelationshipsMixin,
        SearchMixin,
    ):
        assert issubclass(UnifiedCache, mixin)
    assert hasattr(UnifiedCache, "summarize") and hasattr(UnifiedCache, "search_item_rows")
