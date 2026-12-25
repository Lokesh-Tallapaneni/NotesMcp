"""What an automation can react to and what its message can say: the trigger catalog.

Each trigger names the change-log entries it matches and the fields a template can use, so the
Settings page draws its event picker and field reference from here, and an agent learns the same
over MCP. Matching a change to its events and checking the simple conditions need no database.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, TypedDict

from notesmcp.core.change_log import webhook_event
from notesmcp.core.errors import ValidationError


class TemplateValues(TypedDict, total=False):
    """What a message or a channel's request is rendered over; each part is the catalog's fields."""

    event: dict[str, Any]
    who: dict[str, str]
    item: dict[str, Any]
    change: dict[str, Any]
    server: dict[str, str]
    comment: dict[str, Any]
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
)
TRIGGER_NAMES: Final[frozenset[str]] = frozenset(t.name for t in TRIGGERS)
_LABELS: Final[dict[str, str]] = {t.name: t.label for t in TRIGGERS}


def trigger_label(name: str) -> str:
    return _LABELS.get(name, name)


def fields_for(events: Sequence[str]) -> tuple[TemplateField, ...]:
    """The fields a template for ``events`` can use: the item's, the change's and the comment's
    where one of the events has them, and the common ones."""
    fields = [*_COMMON_FIELDS, *_ITEM_FIELDS]
    if "item.updated" in events:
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


# Conditions -------------------------------------------------------------------------------------

WHO_KINDS: Final[frozenset[str]] = frozenset({"person", "agent", "source", "system"})
ASSIGNEE_RULES: Final[frozenset[str]] = frozenset({"anyone", "set", "none", "me"})
KINDS: Final[frozenset[str]] = frozenset({"task", "note"})
_LISTS: Final = ("projects", "tags_any", "tags_all", "who", "sources", "changed_fields")
MAX_EXPRESSION_CHARS: Final[int] = 500


def checked_conditions(raw: Mapping[str, Any]) -> dict[str, Any]:
    """``raw`` as stored: only known keys, each of the right shape (a ValidationError names the
    field that is not). Empty values are dropped, so ``{}`` matches every event."""
    known = {*_LISTS, "assignee", "kind", "expression"}
    unknown = sorted(set(raw) - known)
    if unknown:
        raise ValidationError(
            field="conditions", reason=f"unknown condition {unknown[0]}; known: {sorted(known)}"
        )
    out: dict[str, Any] = {}
    for name in _LISTS:
        value = raw.get(name)
        if value in (None, []):
            continue
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise ValidationError(field=f"conditions.{name}", reason="a list of names")
        out[name] = list(dict.fromkeys(value))
    bad_who = sorted(set(out.get("who", [])) - WHO_KINDS)
    if bad_who:
        raise ValidationError(field="conditions.who", reason=f"one of {sorted(WHO_KINDS)}")
    for name, allowed in (("assignee", ASSIGNEE_RULES), ("kind", KINDS)):
        value = raw.get(name)
        if value in (None, "", "anyone"):
            continue
        if not isinstance(value, str) or value not in allowed:
            raise ValidationError(field=f"conditions.{name}", reason=f"one of {sorted(allowed)}")
        out[name] = value
    expression = raw.get("expression")
    if expression not in (None, ""):
        if not isinstance(expression, str) or len(expression) > MAX_EXPRESSION_CHARS:
            raise ValidationError(
                field="conditions.expression",
                reason=f"an expression of at most {MAX_EXPRESSION_CHARS} characters",
            )
        out["expression"] = expression.strip()
    return out


# What is left of an item deleted for good is its id: these conditions can never hold for it.
_NEED_THE_ITEM: Final = ("projects", "tags_any", "tags_all", "sources", "kind", "assignee")


def deleted_item_conflict(events: Sequence[str], conditions: Mapping[str, Any]) -> str | None:
    """The condition that "Item deleted" could never meet, if both are chosen (as webhooks, a
    deletion reaches only automations that do not narrow by project, tag, source or kind)."""
    if "item.deleted" not in events:
        return None
    return next((name for name in _NEED_THE_ITEM if conditions.get(name)), None)


def passes_simple(
    conditions: Mapping[str, Any],
    context: Mapping[str, Any],
    *,
    allowed_projects: frozenset[str] | None,
    me: str | None,
) -> bool:
    """Whether ``context`` (an event's template values, plus ``item.project_id``) meets every
    condition but the expression. ``allowed_projects`` is the chosen projects with their
    sub-projects (None: any); ``me`` is the owner's name as an assignee."""
    item = context.get("item") or {}
    if allowed_projects is not None and item.get("project_id") not in allowed_projects:
        return False
    tags = {str(t).casefold() for t in item.get("tags") or ()}
    wanted_any = {t.casefold() for t in conditions.get("tags_any", ())}
    if wanted_any and not wanted_any & tags:
        return False
    if not {t.casefold() for t in conditions.get("tags_all", ())} <= tags:
        return False
    who = conditions.get("who")
    if who and (context.get("who") or {}).get("kind") not in who:
        return False
    sources = conditions.get("sources")
    if sources and item.get("source") not in sources:
        return False
    if conditions.get("kind") and item.get("kind") != conditions["kind"]:
        return False
    assignee = item.get("assignee") or ""
    rule = conditions.get("assignee")
    if (
        (rule == "set" and not assignee)
        or (rule == "none" and assignee)
        or (rule == "me" and (not me or assignee.casefold() != me.casefold()))
    ):
        return False
    changed = conditions.get("changed_fields")
    if changed and (context.get("event") or {}).get("name") == "item.updated":
        return bool(set(changed) & set((context.get("change") or {}).get("fields") or ()))
    return True


__all__ = [
    "MAX_EXPRESSION_CHARS",
    "TRIGGERS",
    "TRIGGER_NAMES",
    "TemplateField",
    "TemplateValues",
    "Trigger",
    "checked_conditions",
    "deleted_item_conflict",
    "events_of_change",
    "fields_for",
    "passes_simple",
    "trigger_label",
]
