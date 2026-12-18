"""What a new local item may carry, checked before anything is written."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from notesmcp.cache._priorities import PRIORITY_LEVELS
from notesmcp.core.errors import ValidationError
from notesmcp.core.recurrence import parse_rule


@dataclass(frozen=True, slots=True)
class NewItemShape:
    """Whether the new item is a task, and the stored key of its repeat rule."""

    is_task: bool
    repeat_rule: str | None


def check_new_item(
    *,
    is_task: bool | None,
    due_at: datetime | None,
    priority: str | None,
    repeat: str | None,
) -> NewItemShape:
    """``is_task=None`` lets the item decide: a due date or a repeat makes it a task."""
    task = _task_flag(is_task, due_at=due_at, repeat=repeat)
    if priority is not None and priority not in PRIORITY_LEVELS:
        raise ValidationError(
            field="priority", reason=f"must be one of {', '.join(PRIORITY_LEVELS)}"
        )
    return NewItemShape(is_task=task, repeat_rule=_repeat_key(repeat, is_task=task))


def _task_flag(is_task: bool | None, *, due_at: datetime | None, repeat: str | None) -> bool:
    """Only tasks are due: a dated create is a task unless it was asked to be a note."""
    if is_task is None:
        return due_at is not None or repeat is not None
    if not is_task and due_at is not None:
        raise ValidationError(
            field="due", reason="only tasks have a due date; this item is a note (is_task=false)"
        )
    return is_task


def _repeat_key(repeat: str | None, *, is_task: bool) -> str | None:
    if repeat is None:
        return None
    if not is_task:
        raise ValidationError(field="repeat", reason="only tasks can repeat; this item is a note")
    return parse_rule(repeat).key()


__all__ = ["NewItemShape", "check_new_item"]
