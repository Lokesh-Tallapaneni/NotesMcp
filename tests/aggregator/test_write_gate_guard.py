"""Guard: item mutations reach the cache only through the aggregator's write gate."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import notesmcp
from notesmcp.cache._assignees import AssigneesMixin
from notesmcp.cache._pins import PinsMixin
from notesmcp.cache._plans import PlansMixin
from notesmcp.cache._priorities import PrioritiesMixin
from notesmcp.cache._recurrence import RecurrenceMixin
from notesmcp.cache._relationships import RelationshipsMixin

SRC = Path(notesmcp.__file__).resolve().parent
_ITEM_MIXINS = (
    PinsMixin,
    PrioritiesMixin,
    PlansMixin,
    RecurrenceMixin,
    RelationshipsMixin,
    AssigneesMixin,
)
_WRITE_VERBS = ("set_", "add_", "remove_", "pin_", "unpin_", "upsert_", "record_", "clear_")
# Item writes that live on the cache class itself rather than in a per-table mixin.
_ITEM_ROW_WRITES = frozenset({"upsert_item", "add_item_tag", "remove_item_tag"})
# Mixin writes that do not change an item, one reason each.
NOT_ITEM_WRITES = {"set_my_name": "the owner's own name for assignee matching, a setting"}
# Directories and modules allowed to write items straight into the cache, one reason each.
EXEMPT = {
    "aggregator/": "the gate and its collaborators",
    "cache/": "the cache itself",
    "sources/": "sync mirrors what the provider says: no actor, no agent rules",
}


def _mutating_methods() -> frozenset[str]:
    names = {
        name
        for mixin in _ITEM_MIXINS
        for name, fn in vars(mixin).items()
        if inspect.iscoroutinefunction(fn) and name.startswith(_WRITE_VERBS)
    }
    return frozenset((names | _ITEM_ROW_WRITES) - NOT_ITEM_WRITES.keys())


def _receiver_is_cache(node: ast.expr) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr in {"cache", "_cache"}
    return isinstance(node, ast.Name) and node.id in {"cache", "_cache"}


def _offenders(root: Path, methods: frozenset[str]) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root).as_posix()
        if any(relative.startswith(prefix) for prefix in EXEMPT):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in methods
                and _receiver_is_cache(node.func.value)
            ):
                found.append(f"{relative}:{node.lineno}:{node.func.attr}")
    return found


def test_the_mutating_method_list_is_derived_and_covers_the_settings_writes() -> None:
    assert {
        "pin_item",
        "unpin_item",
        "set_priority",
        "set_plan",
        "set_recurrence",
        "add_dependency",
        "remove_dependency",
        "set_item_parent",
        "add_link",
        "remove_link",
        "set_assignee",
        "upsert_item",
    } <= _mutating_methods()


def test_no_module_outside_the_gate_writes_items_into_the_cache() -> None:
    assert _offenders(SRC, _mutating_methods()) == []


def test_the_guard_catches_a_service_that_writes_the_cache(tmp_path: Path) -> None:
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "x.py").write_text(
        "async def f(agg, cache):\n"
        "    await agg.cache.set_priority('i', 'high')\n"
        "    await cache.pin_item('i')\n"
        "    await agg.set_priority('i', 'high')\n",
        encoding="utf-8",
    )
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "y.py").write_text(
        "async def g(cache):\n    await cache.upsert_item(id='i')\n", encoding="utf-8"
    )
    assert _offenders(tmp_path, _mutating_methods()) == [
        "services/x.py:2:set_priority",
        "services/x.py:3:pin_item",
    ]
