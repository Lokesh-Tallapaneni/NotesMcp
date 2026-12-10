"""What a sync changed in the cache, recorded by the provider store as the provider writes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

# The fields a change-log diff shows, the same ones a local edit logs.
DIFF_FIELDS = (
    "title",
    "body",
    "is_task",
    "done",
    "due_at",
    "snoozed_until",
    "project_id",
    "archived",
)
_BOOLEANS = frozenset({"is_task", "done", "archived", "assigned_to_me"})
# Change-log actor prefix of the changes a sync brought in: ``source:<name>``.
SOURCE_ACTOR_PREFIX = "source:"
# Change-log ops of what a sync wrote; History reads each one as a change made in the source.
SYNC_CREATE = "sync_create"
SYNC_UPDATE = "sync_update"
SYNC_COMPLETE = "sync_complete"
SYNC_REOPEN = "sync_reopen"
SYNC_DELETE = "sync_delete"


def item_state(row: Mapping[str, Any]) -> dict[str, Any]:
    """A cache row's diffable fields, booleans as ``bool``."""
    return {f: bool(row[f]) if f in _BOOLEANS else row[f] for f in DIFF_FIELDS}


def sync_log_entry(
    before: Mapping[str, Any] | None, after: Mapping[str, Any] | None, title: str
) -> tuple[str, dict[str, list[Any]]] | None:
    """The change-log op and diff for one synced item write, or None when nothing changed.

    ``after`` is the stored row when an existing one was rewritten; ``title`` names a new item.
    """
    if before is None or before["is_placeholder"]:
        return SYNC_CREATE, {"__created__": [None, title]}
    if after is None:
        return None
    old, new = item_state(before), item_state(after)
    diff = {f: [old[f], new[f]] for f in DIFF_FIELDS if old[f] != new[f]}
    if not diff:
        return None
    if "done" in diff:
        return (SYNC_COMPLETE if new["done"] else SYNC_REOPEN), diff
    return SYNC_UPDATE, diff


@dataclass(frozen=True, slots=True)
class SyncChanges:
    """Item ids by what happened to them; ``diffs`` gives each update as ``{field: (old, new)}``."""

    created: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    completed: tuple[str, ...] = ()  # done: false -> true
    reopened: tuple[str, ...] = ()  # done: true -> false
    deleted: tuple[str, ...] = ()
    assigned: tuple[str, ...] = ()  # assigned_to_me: false -> true
    diffs: Mapping[str, Mapping[str, tuple[Any, Any]]] = field(
        default_factory=lambda: MappingProxyType({})
    )

    @property
    def touched(self) -> tuple[str, ...]:
        """Every item created, updated or deleted, once, in that order."""
        return tuple(dict.fromkeys((*self.created, *self.updated, *self.deleted)))

    def __bool__(self) -> bool:
        return bool(self.touched)


class SyncChangeRecorder:
    """Collects one source's changes until ``take`` hands them over and starts again."""

    __slots__ = ("_assigned", "_completed", "_created", "_deleted", "_diffs", "_reopened")

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._created: dict[str, None] = {}
        self._completed: dict[str, None] = {}
        self._reopened: dict[str, None] = {}
        self._deleted: dict[str, None] = {}
        self._assigned: dict[str, None] = {}
        self._diffs: dict[str, dict[str, tuple[Any, Any]]] = {}

    def created(self, item_id: str, *, done: bool, assigned: bool) -> None:
        self._created[item_id] = None
        if done:
            self._completed[item_id] = None
        if assigned:
            self._assigned[item_id] = None

    def updated(self, item_id: str, before: Mapping[str, Any], after: Mapping[str, Any]) -> None:
        """Record a stored row's change; ``before`` and ``after`` are cache rows."""
        old, new = item_state(before), item_state(after)
        diff = {f: (old[f], new[f]) for f in DIFF_FIELDS if old[f] != new[f]}
        if diff and item_id not in self._created:
            earlier = self._diffs.setdefault(item_id, {})
            for name, (was, now) in diff.items():
                earlier[name] = (earlier[name][0] if name in earlier else was, now)
        if not old["done"] and new["done"]:
            self._completed[item_id] = None
            self._reopened.pop(item_id, None)
        elif old["done"] and not new["done"]:
            self._reopened[item_id] = None
            self._completed.pop(item_id, None)
        if not before["assigned_to_me"] and after["assigned_to_me"]:
            self._assigned[item_id] = None

    def deleted(self, item_ids: list[str]) -> None:
        for item_id in item_ids:
            self._deleted[item_id] = None

    def take(self) -> SyncChanges:
        """The changes recorded since the last ``take``; the recorder starts empty again."""
        deleted = self._deleted
        diffs = {
            item_id: {f: pair for f, pair in diff.items() if pair[0] != pair[1]}
            for item_id, diff in self._diffs.items()
            if item_id not in deleted
        }
        diffs = {item_id: diff for item_id, diff in diffs.items() if diff}
        changes = SyncChanges(
            created=tuple(i for i in self._created if i not in deleted),
            updated=tuple(diffs),
            completed=tuple(i for i in self._completed if i not in deleted),
            reopened=tuple(i for i in self._reopened if i not in deleted),
            deleted=tuple(deleted),
            assigned=tuple(i for i in self._assigned if i not in deleted),
            diffs=MappingProxyType({k: MappingProxyType(v) for k, v in diffs.items()}),
        )
        self._reset()
        return changes


__all__ = [
    "DIFF_FIELDS",
    "SOURCE_ACTOR_PREFIX",
    "SYNC_COMPLETE",
    "SYNC_CREATE",
    "SYNC_DELETE",
    "SYNC_REOPEN",
    "SYNC_UPDATE",
    "SyncChangeRecorder",
    "SyncChanges",
    "item_state",
    "sync_log_entry",
]
