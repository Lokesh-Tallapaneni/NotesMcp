"""Smoke test: item operations are auto-discovered and callable.

Covers the Stage 2 CRUD migrations plus Stage 3a's ``update_item``.
"""

from __future__ import annotations

from notesmcp.registry import all_operations
from notesmcp.registry.discovery import discover_all

_EXPECTED = {
    "get_item",
    "add_item",
    "mark_done",
    "mark_undone",
    "snooze",
    "set_body",
    "archive_item",
    "update_item",
}


def test_item_operations_registered() -> None:
    discover_all()
    names = {e.name for e in all_operations()}
    assert names >= _EXPECTED


def test_item_handlers_callable() -> None:
    discover_all()
    by_name = {e.name: e for e in all_operations()}
    for name in _EXPECTED:
        assert callable(by_name[name].handler), name
