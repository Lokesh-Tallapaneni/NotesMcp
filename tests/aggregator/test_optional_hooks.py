"""Every source has the hooks, so the aggregator calls them instead of probing for them."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from notesmcp.providers.base import BaseSource
from notesmcp.sources.azure.source import AzureSource

AGGREGATOR_DIR = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "aggregator"
HOOKS = {"note_sync_failure", "restore_sync_state", "close", "identity_matches"}


def _probed_hooks(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "hasattr"}
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value in HOOKS
        ):
            found.append(f"{path.name}:{node.lineno} {node.args[1].value}")
    return found


def test_the_aggregator_never_probes_a_source_for_a_hook() -> None:
    probes = [hit for path in sorted(AGGREGATOR_DIR.glob("*.py")) for hit in _probed_hooks(path)]
    assert probes == []


def test_azure_uses_the_default_identity_match() -> None:
    assert "identity_matches" not in vars(AzureSource)
    assert AzureSource.identity_matches is BaseSource.identity_matches


@pytest.mark.parametrize(
    ("upn", "value", "expected"),
    [
        ("me@example.com", "ME@EXAMPLE.COM", True),
        ("me@example.com", "you@example.com", False),
        ("", "", False),
    ],
)
def test_azure_identity_match_ignores_case(upn: str, value: str, expected: bool) -> None:
    source = object.__new__(AzureSource)
    source._upn = upn
    assert source.identity_matches(value) is expected
