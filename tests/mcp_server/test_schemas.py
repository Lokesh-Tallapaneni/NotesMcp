"""Drift guard for TOOL_DESCRIPTIONS vs Tools public methods.

Veloce auto-derives the JSON Schema from each method's type hints, so this
guard only enforces the description registry / method-name mapping.
"""

from __future__ import annotations

import inspect

from notesmcp.mcp_server.schemas import TOOL_DESCRIPTIONS
from notesmcp.mcp_server.tools import Tools


def _public_tool_methods() -> set[str]:
    return {
        name
        for name, _ in inspect.getmembers(Tools, predicate=inspect.isfunction)
        if not name.startswith("_")
    }


def test_every_public_method_has_a_description() -> None:
    expected = _public_tool_methods()
    described = set(TOOL_DESCRIPTIONS)
    missing = expected - described
    extra = described - expected
    assert not missing, f"tools.Tools has methods with no description: {missing}"
    assert not extra, f"TOOL_DESCRIPTIONS has entries with no method: {extra}"


def test_descriptions_are_non_empty() -> None:
    for name, description in TOOL_DESCRIPTIONS.items():
        assert description, f"{name} has empty description"
        assert len(description) >= 20, (
            f"{name} description is suspiciously short ({len(description)} chars)"
        )


def test_tool_count_is_thirty_four() -> None:
    # The wire-level smoke (scripts/mcp_client_test.py) asserts the server
    # advertises exactly 34 tools; this in-process check fails fast if the
    # count drifts before the wire test runs.
    assert len(TOOL_DESCRIPTIONS) == 34
