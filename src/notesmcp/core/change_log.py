"""What a change-log entry means: who made it, and which webhook event it is."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any, Final

from notesmcp.core.sync_changes import (
    SOURCE_ACTOR_PREFIX,
    SYNC_COMPLETE,
    SYNC_CREATE,
    SYNC_DELETE,
    SYNC_REOPEN,
)

# Ops the server runs on its own (the archive purge, an import): logged as "system".
HOUSEKEEPING_OPS: Final = frozenset({"purge_item", "import_remote"})

# The events a webhook can ask for, in the order the Settings page lists them.
WEBHOOK_EVENTS: Final[tuple[str, ...]] = (
    "item.created",
    "item.updated",
    "item.completed",
    "item.reopened",
    "item.archived",
    "item.restored",
    "item.deleted",
    "comment.created",
    "record.created",
    "record.updated",
    "record.archived",
    "record.restored",
    "record.deleted",
)
# What each op of the record event log is; an op it does not name is no event.
RECORD_EVENT_OF_OP: Final[Mapping[str, str]] = MappingProxyType(
    {
        "create": "record.created",
        "update": "record.updated",
        "archive": "record.archived",
        "restore": "record.restored",
        "delete": "record.deleted",
    }
)
# Every other logged op is an edit: "item.updated".
_EVENT_OF_OP: Final[Mapping[str, str]] = MappingProxyType(
    {
        "add_item": "item.created",
        "import_remote": "item.created",
        SYNC_CREATE: "item.created",
        "mark_done": "item.completed",
        SYNC_COMPLETE: "item.completed",
        "mark_undone": "item.reopened",
        SYNC_REOPEN: "item.reopened",
        "archive_item": "item.archived",
        "restore_item": "item.restored",
        "purge_item": "item.deleted",
        SYNC_DELETE: "item.deleted",
        "add_comment": "comment.created",
    }
)

# The kinds of change Activity filters by, each with its ops; "edited" is every op no other kind
# names, so a new op is found there, and "refused" is every refused write.
_OPS_OF_KIND: Final[Mapping[str, tuple[str, ...]]] = MappingProxyType(
    {
        "created": ("add_item", "import_remote", SYNC_CREATE),
        "completed": ("mark_done", "mark_undone", SYNC_COMPLETE, SYNC_REOPEN),
        "moved": ("set_project", "set_parent"),
        "linked": ("add_dependency", "remove_dependency"),
        "deleted": ("archive_item", "restore_item", "purge_item", "delete_tag", SYNC_DELETE),
    }
)
CHANGE_KINDS: Final[tuple[str, ...]] = (
    "created",
    "edited",
    "moved",
    "completed",
    "linked",
    "deleted",
    "refused",
)


def ops_of_kind(kind: str) -> tuple[tuple[str, ...], bool]:
    """The ops a change kind holds, and whether it holds them or everything but them."""
    if kind == "edited":
        return tuple(op for ops in _OPS_OF_KIND.values() for op in ops), False
    return _OPS_OF_KIND[kind], True


def actor_kind(r: Mapping[str, Any]) -> str:
    """Who made a logged change: "agent", "system" (housekeeping), "source" (a sync) or "person"."""
    if r.get("by_agent"):
        return "agent"
    if str(r.get("actor_prefix") or "").startswith(SOURCE_ACTOR_PREFIX):
        return "source"
    if r.get("actor_prefix") == "system" and r.get("op") in HOUSEKEEPING_OPS:
        return "system"
    return "person"


def webhook_event(item_id: str, op: str, diff: Mapping[str, Any] | None) -> str | None:
    """The event a change-log entry is, or None for one no webhook sends (a refusal, a tag)."""
    if op.startswith("refused:") or item_id.startswith("tag:"):
        return None
    if op == "sync" and diff and "__created__" in diff:
        return "item.created"  # a row logged before synced changes had their own ops
    return _EVENT_OF_OP.get(op, "item.updated")


def webhook_events(item_id: str, op: str, diff: Mapping[str, Any] | None) -> frozenset[str]:
    """:func:`webhook_event` as a set. A webhook has no "assigned" event, as an automation has: a
    new assignee is ``item.updated`` to it."""
    event = webhook_event(item_id, op, diff)
    return frozenset() if event is None else frozenset({event})


def wants_records(events: Iterable[str]) -> bool:
    """Whether someone asking for ``events`` reads the record event log at all."""
    return any(e.startswith("record.") for e in events)


__all__ = [
    "CHANGE_KINDS",
    "HOUSEKEEPING_OPS",
    "RECORD_EVENT_OF_OP",
    "WEBHOOK_EVENTS",
    "actor_kind",
    "ops_of_kind",
    "wants_records",
    "webhook_event",
    "webhook_events",
]
