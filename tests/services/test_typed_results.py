"""Service results are typed, so mypy checks the fields a route reads (P2-22).

A public service function may not return ``dict[str, Any]``: return a ``TypedDict`` or a frozen
dataclass. The functions listed below pass a cache row through, or build a shape that depends on
user data (a record's fields, an export); the list only shrinks.
"""

from __future__ import annotations

import ast
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "services"

UNTYPED = frozenset(
    {
        "archive_record",
        "build_export",
        "check_recurrence",
        "compact_record",
        "create_view",
        "define_type",
        "edit_type",
        "find_records",
        # find_records split in two (d904e2a0c); both get a typed result in the same change.
        "find_records_of",
        "post_update",
        "record_view",
        "require_item",
        "require_project",
        "set_mode",
        "set_recurrence",
    }
)


def _untyped_results() -> set[str]:
    found: set[str] = set()
    for path in SERVICES.glob("*.py"):
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if (
                isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and not node.name.startswith("_")
                and node.returns is not None
                and ast.unparse(node.returns) == "dict[str, Any]"
            ):
                found.add(node.name)
    return found


def test_no_new_service_returns_an_untyped_dict() -> None:
    assert _untyped_results() <= UNTYPED, sorted(_untyped_results() - UNTYPED)


def test_the_untyped_list_only_shrinks() -> None:
    assert _untyped_results() >= UNTYPED, (
        f"now typed, drop from UNTYPED: {sorted(UNTYPED - _untyped_results())}"
    )
