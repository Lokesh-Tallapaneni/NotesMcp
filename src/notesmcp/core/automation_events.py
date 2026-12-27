"""What an automation can react to and what its message can say: the trigger catalog.

Each trigger names the change-log entries it matches and the fields a template can use, so the
Settings page draws its event picker and field reference from here, and an agent learns the same
over MCP. The conditions are ``core.conditions``, shared with webhooks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypedDict

from notesmcp.core.change_log import webhook_event


class TemplateValues(TypedDict, total=False):
    """What a message or a channel's request is rendered over; each part is the catalog's fields."""

    event: dict[str, Any]
    who: dict[str, str]
    item: dict[str, Any]
    change: dict[str, Any]
    server: dict[str, str]
    comment: dict[str, Any]
    record: dict[str, Any]
    message: str


@dataclass(frozen=True, slots=True)
class TemplateField:
    """One value a template can use, as ``{{ path }}``, with an example of what it holds."""

    path: str
    description: str
    example: str


@dataclass(frozen=True, slots=True)
class Trigger:
    name: str
    group: str
    label: str
    description: str


_ITEM_FIELDS: Final[tuple[TemplateField, ...]] = (
    TemplateField("item.title", "the item's title, links shown as their text", "Pay rent"),
    TemplateField("item.ref", "how people quote it: #123, or the source's own number", "#42"),
    TemplateField(
        "item.url", "a link to the item on this server", "https://notes.example/item/01J…"
    ),
    TemplateField("item.kind", '"task" or "note"', "task"),
    TemplateField("item.done", "whether the task is done", "true"),
    TemplateField("item.project", "the project's path, or empty", "Home › Bills"),  # noqa: RUF001
    TemplateField("item.tags", "the item's tags, a list", '["money", "monthly"]'),
    TemplateField("item.due", "when it is due (ISO time), or empty", "2026-12-31T09:00:00+05:30"),
    TemplateField(
        "item.due_text", "when it is due, in words, in the server's zone", "Thu 31 Dec 09:00"
    ),
    TemplateField("item.assignee", "who it is assigned to, or empty", "Sam"),
    TemplateField("item.priority", "high, medium, low, or empty", "high"),
    TemplateField(
        "item.body", "the item's text (Markdown); use | truncate(300)", "Due on the 1st…"
    ),
    TemplateField("item.source", "the source it lives in, as Settings › Sources names it", "local"),  # noqa: RUF001
    TemplateField(
        "item.source_url", "the item's page at its source, or empty", "https://example.com/42"
    ),
)
_RECORD_FIELDS: Final[tuple[TemplateField, ...]] = (
    TemplateField("record.title", "the record's title, as its table shows it", "Acme renewal"),
    TemplateField(
        "record.url", "a link to the record on this server", "https://notes.example/record/01J…"
    ),
    TemplateField("record.type", "the name of its record type", "Deal"),
    TemplateField("record.project", "the path of its project", "Work › Sales"),  # noqa: RUF001
    TemplateField("record.archived", "whether the record is archived", "false"),
    TemplateField(
        "record.fields",
        "its own fields by name, as record.fields.stage: a link to a record reads as that "
        "record's title, money as text, a field without a value as empty",
        '{"stage": "Won", "amount": "1200.00 EUR"}',
    ),
)
_CHANGE_FIELDS: Final[tuple[TemplateField, ...]] = (
    TemplateField("change.fields", "the fields this change set, a list", '["due_at", "title"]'),
    TemplateField(
        "change.before", "each changed field's value before, by name", '{"title": "Rent"}'
    ),
    TemplateField(
        "change.after", "each changed field's value after, by name", '{"title": "Pay rent"}'
    ),
)
_COMMON_FIELDS: Final[tuple[TemplateField, ...]] = (
    TemplateField("event.name", "the trigger's name", "item.completed"),
    TemplateField("event.label", "the trigger in words", "Task completed"),
    TemplateField("event.at", "when it happened (ISO time)", "2026-12-25T10:02:11+00:00"),
    TemplateField(
        "event.at_text", "when it happened, in words, in the server's zone", "Fri 25 Dec 15:32"
    ),
    TemplateField("who.name", 'who made the change: "You", an agent or a source', "You"),
    TemplateField("who.kind", '"person", "agent", "source" (a sync) or "system"', "agent"),
    TemplateField("server.url", "this server's address", "https://notes.example"),
)
_COMMENT_FIELDS: Final[tuple[TemplateField, ...]] = (
    TemplateField(
        "comment.body",
        "the comment's text (empty for a comment on a synced item: its source keeps it)",
        "Done, paid by card.",
    ),
)

TRIGGERS: Final[tuple[Trigger, ...]] = (
    Trigger(
        "item.created", "Items", "Item created", "A task or note was added, here or at a source."
    ),
    Trigger(
        "item.updated", "Items", "Item changed", "A field changed: title, text, due date, project…"
    ),
    Trigger("item.completed", "Items", "Task completed", "A task was marked done."),
    Trigger("item.reopened", "Items", "Task reopened", "A done task was opened again."),
    Trigger("item.assigned", "Items", "Item assigned", "Someone was assigned, or it became yours."),
    Trigger("item.archived", "Items", "Item archived", "An item was archived."),
    Trigger("item.restored", "Items", "Item restored", "An archived item was brought back."),
    Trigger(
        "item.deleted",
        "Items",
        "Item deleted",
        "An item was deleted for good, here or at its source.",
    ),
    Trigger("comment.created", "Comments", "Comment added", "Someone commented on an item."),
    Trigger("record.created", "Records", "Record created", "A record was added to a type."),
    Trigger("record.updated", "Records", "Record changed", "A value of a record changed."),
    Trigger("record.archived", "Records", "Record archived", "A record was archived."),
    Trigger(
        "record.restored", "Records", "Record restored", "An archived record was brought back."
    ),
    Trigger("record.deleted", "Records", "Record deleted", "A record was deleted for good."),
)
TRIGGER_NAMES: Final[frozenset[str]] = frozenset(t.name for t in TRIGGERS)
_LABELS: Final[dict[str, str]] = {t.name: t.label for t in TRIGGERS}


def trigger_label(name: str) -> str:
    return _LABELS.get(name, name)


def is_record_event(event: str) -> bool:
    return event.startswith("record.")


def fields_for(events: Sequence[str]) -> tuple[TemplateField, ...]:
    """The fields a template for ``events`` can use: the item's, the record's, the change's and
    the comment's where one of the events has them, and the common ones."""
    fields = [*_COMMON_FIELDS]
    if any(not is_record_event(e) for e in events):
        fields.extend(_ITEM_FIELDS)
    if any(is_record_event(e) for e in events):
        fields.extend(_RECORD_FIELDS)
    if "item.updated" in events or "record.updated" in events:
        fields.extend(_CHANGE_FIELDS)
    if "comment.created" in events:
        fields.extend(_COMMENT_FIELDS)
    return tuple(fields)


def events_of_change(item_id: str, op: str, diff: Mapping[str, Any] | None) -> frozenset[str]:
    """The triggers a change-log entry is: one event, two for a sync that also assigned the item
    to you, none for a refusal or a tag change."""
    if op == "set_assignee":
        return frozenset({"item.assigned"})
    event = webhook_event(item_id, op, diff)
    if event is None:
        return frozenset()
    became_mine = bool(diff and "assigned_to_me" in diff and not diff["assigned_to_me"][0]
                       and diff["assigned_to_me"][1])  # fmt: skip
    return frozenset({event, "item.assigned"} if became_mine else {event})


__all__ = [
    "TRIGGERS",
    "TRIGGER_NAMES",
    "TemplateField",
    "TemplateValues",
    "Trigger",
    "events_of_change",
    "fields_for",
    "is_record_event",
    "trigger_label",
]
