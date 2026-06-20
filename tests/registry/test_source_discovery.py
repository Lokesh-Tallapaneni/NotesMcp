"""Source registry discovery — drift guard for the 8 known source providers."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from notesmcp.registry import all_sources
from notesmcp.registry._state import _reset_for_tests
from notesmcp.registry.discovery import discover_all

_EXPECTED_SOURCE_NAMES = frozenset(
    {"local", "github", "notion", "azure", "todoist", "dropbox", "s3", "gdrive"}
)


@pytest.fixture(autouse=True)
def _isolate_registries() -> Iterator[None]:
    _reset_for_tests()
    yield
    _reset_for_tests()


def test_all_8_sources_are_registered() -> None:
    discover_all()
    names = {entry.name for entry in all_sources()}
    assert names == _EXPECTED_SOURCE_NAMES, (
        f"expected exactly {sorted(_EXPECTED_SOURCE_NAMES)} sources, got {sorted(names)}"
    )


def test_source_names_are_unique() -> None:
    discover_all()
    names = [entry.name for entry in all_sources()]
    assert len(names) == len(set(names)), f"duplicate source names: {names}"
