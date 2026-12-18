"""UnifiedCache methods start with a verb (CACHE-020).

Reads are ``get_`` (one, or a map ``_by_ids``), ``list_`` (rows), ``count_``, ``find_``/``search_``
or a ``has_``/``is_`` predicate; writes and maintenance name what they do. A noun-first name such as
``tag_counts`` hides whether a call reads or writes, so a new one fails here.
"""

from __future__ import annotations

import inspect

from notesmcp.cache.unified import UnifiedCache

READS = {"get", "list", "count", "find", "search", "has", "is", "read"}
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


def _public_methods() -> list[str]:
    return sorted(
        name
        for name, value in inspect.getmembers(UnifiedCache)
        if not name.startswith("_") and callable(value)
    )


def test_every_cache_method_starts_with_a_known_verb() -> None:
    names = _public_methods()
    assert len(names) > 150
    assert [n for n in names if n.split("_")[0] not in READS | WRITES] == []


def test_a_by_ids_read_takes_ids() -> None:
    wrong = [
        name
        for name in _public_methods()
        if name.endswith("_by_ids")
        and not any("ids" in p for p in inspect.signature(getattr(UnifiedCache, name)).parameters)
    ]
    assert wrong == []
