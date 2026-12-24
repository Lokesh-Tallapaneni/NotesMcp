"""UnifiedCache methods start with a verb (CACHE-020).

Reads are ``get_`` (one, or a map ``_by_ids``), ``list_`` (rows), ``count_``, ``find_``/``search_``
or a ``has_``/``is_`` predicate; writes and maintenance name what they do. A noun-first name such as
``tag_counts`` hides whether a call reads or writes, so a new one fails here.
"""

from __future__ import annotations

import inspect

import pytest

from notesmcp.cache.agents import AgentStore
from notesmcp.cache.unified import UnifiedCache

# The cache and the repositories split from it, each with its own public surface.
CLASSES: tuple[type, ...] = (UnifiedCache, AgentStore)

# "wait" blocks until something happens (wait_until_abandoned) and writes nothing.
READS = {"get", "list", "count", "find", "search", "has", "is", "read", "wait"}
WRITES = {
    "accept", "add", "backup", "batch", "claim", "clear", "close", "connect", "create", "defer",
    "delete",
    "dismiss",
    "ensure", "insert", "link", "mark", "merge", "migrate", "open", "optimize", "pin", "prune",
    "purge", "rebuild", "reconcile", "record", "rekey", "remove", "rename", "replace", "resolve",
    "restore",
    "save",
    "set", "stamp", "transaction", "unlink", "unpin", "update", "upsert", "verify",
}  # fmt: skip


def _public_methods(cls: type) -> list[str]:
    return sorted(
        name
        for name, value in inspect.getmembers(cls)
        if not name.startswith("_") and callable(value)
    )


@pytest.mark.parametrize("cls", CLASSES)
def test_every_cache_method_starts_with_a_known_verb(cls: type) -> None:
    names = _public_methods(cls)
    assert len(names) > 50
    assert [n for n in names if n.split("_")[0] not in READS | WRITES] == []


@pytest.mark.parametrize("cls", CLASSES)
def test_a_by_ids_read_takes_ids(cls: type) -> None:
    wrong = [
        name
        for name in _public_methods(cls)
        if name.endswith("_by_ids")
        and not any("ids" in p for p in inspect.signature(getattr(cls, name)).parameters)
    ]
    assert wrong == []
