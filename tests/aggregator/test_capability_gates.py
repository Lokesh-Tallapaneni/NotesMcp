"""The registry decides what a provider can do; the class only narrows the type (audit P1-6).

A provider that has a method its spec does not declare must not be used for it, and every runtime
check against a capability Protocol first asks the registry.
"""

from __future__ import annotations

import ast
from pathlib import Path

from notesmcp.providers.contract import searchable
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


async def test_an_import_is_logged_by_the_write_guard_with_its_key_and_call() -> None:
    from notesmcp.security.scope import Actor, acting_as, with_request_id
    from tests.mcp_server._helpers import make_service

    svc = await make_service()
    item = await svc.add_item(title="Imported issue", is_task=True)

    class _Imports(_Searches):
        async def import_remote(self, external_id: str) -> str:
            return str(item.id)

    svc.sources["github"] = _Imports()  # type: ignore[assignment]
    writer = Actor(prefix="nmk_write", label="writer", scope="write")
    with acting_as(writer), with_request_id("req-import"):
        assert await svc.import_remote("github", "a/b#1") == str(item.id)
    changes = await svc.cache.list_changes(item_id=str(item.id), limit=10)
    imported = [c for c in changes if c["op"] == "import_remote"]
    assert len(imported) == 1
    assert imported[0]["actor_label"] == "writer"
    assert imported[0]["request_id"] == "req-import"
