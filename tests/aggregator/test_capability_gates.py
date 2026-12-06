"""The registry decides what a provider can do; the class only narrows the type (audit P1-6).

A provider that has a method its spec does not declare must not be used for it, and every runtime
check against a capability Protocol first asks the registry.
"""

from __future__ import annotations

import ast
from pathlib import Path

from notesmcp.aggregator.provider import searchable
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
_PROTOCOLS = {"RemoteSearchableSource", "CommentReadableSource", "WebhookAcceptingSource"}


class _Searches:
    async def search_remote(self, query: str, *, limit: int) -> list[object]:
        return []

    async def import_remote(self, external_id: str) -> str:
        return external_id


def test_a_source_is_searchable_only_when_its_spec_declares_it() -> None:
    declared = [n for n in lookup.names() if lookup.has_capability(n, Capability.REMOTE_SEARCH)]
    undeclared = [n for n in lookup.names() if n not in declared]
    assert declared and undeclared
    assert all(searchable(_Searches(), n) for n in declared)
    assert not any(searchable(_Searches(), n) for n in undeclared)
    assert not searchable(object(), declared[0])


def test_every_capability_protocol_check_asks_the_registry_first() -> None:
    unguarded = []
    for path in sorted((SRC / "aggregator").rglob("*.py")):
        for func in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            names = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)}
            calls = {
                c.func.attr for c in ast.walk(func) if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Attribute)
            }  # fmt: skip
            if names & _PROTOCOLS and "isinstance" in names and "has_capability" not in calls:
                unguarded.append(f"{path.relative_to(SRC)}:{func.name}")
    assert unguarded == []
