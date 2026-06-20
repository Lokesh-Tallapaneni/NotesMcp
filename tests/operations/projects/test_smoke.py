"""Smoke test: project operations are auto-discovered and callable."""

from __future__ import annotations

from notesmcp.registry import all_operations
from notesmcp.registry.discovery import discover_all

_EXPECTED = {
    "list_projects",
    "create_project",
    "rename_project",
    "move_project",
    "archive_project",
}


def test_project_operations_registered() -> None:
    discover_all()
    names = {e.name for e in all_operations()}
    assert names >= _EXPECTED


def test_project_handlers_callable() -> None:
    discover_all()
    by_name = {e.name: e for e in all_operations()}
    for name in _EXPECTED:
        assert callable(by_name[name].handler), name
