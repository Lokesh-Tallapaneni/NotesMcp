"""The unified cache stays split along its seams (scalable-architecture §13)."""

from __future__ import annotations

from pathlib import Path

import pytest

CACHE = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "cache"


@pytest.mark.parametrize(
    "name", sorted(p.stem for p in CACHE.glob("*.py") if p.stem not in ("__init__",))
)
def test_each_cache_component_stays_under_the_size_budget(name: str) -> None:
    lines = (CACHE / f"{name}.py").read_text(encoding="utf-8").count("\n")
    assert lines < 450, f"{name}.py has {lines} lines; split it along its seam"


def test_no_two_cache_mixins_define_the_same_name() -> None:
    """A second definition would silently shadow the first, depending on base order."""
    import inspect

    from notesmcp.cache.unified import UnifiedCache

    owners: dict[str, list[str]] = {}
    for mixin in UnifiedCache.__mro__[1:]:
        if not (
            mixin.__module__.startswith("notesmcp.cache._") and mixin.__name__.endswith("Mixin")
        ):
            continue
        for name, value in vars(mixin).items():
            if name.startswith("__"):
                continue
            if inspect.isfunction(value) or isinstance(
                value, property | staticmethod | classmethod
            ):
                owners.setdefault(name, []).append(mixin.__name__)
    assert {name: who for name, who in owners.items() if len(who) > 1} == {}


@pytest.mark.parametrize(
    "clause",
    [
        '"is_task = ?"',
        '"done = ?"',
        '"project_id IS NULL"',
        '"assigned_to_me = ?"',
        '"updated_at < ?"',
        "NOT EXISTS (SELECT 1 FROM dependencies",
    ],
)
def test_find_item_rows_leaves_shared_filters_to_search_filters_sql(clause: str) -> None:
    """Each filter has one implementation (CACHE-017); a second copy can drift from the first."""
    assert clause not in (CACHE / "_item_rows.py").read_text(encoding="utf-8")
