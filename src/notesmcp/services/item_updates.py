"""Editing an item: parse and validate every supplied field, then apply the changes in order."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import DATE_HELP, parse_when, require_when
from notesmcp.core.errors import ConflictError, HeldByRuleError, NotesMCPError, ValidationError
from notesmcp.core.ids import ItemId, as_item_id, as_project_id
from notesmcp.core.models import Item, normalize_tag_names, require_text
from notesmcp.services import pins, plans, priorities, recurrence
from notesmcp.services._shared import require_item
from notesmcp.services.guards import require_aggregator
from notesmcp.services.types import WriteService


def parse_expected(value: str | None) -> datetime | None:
    """Parse the caller's ``expected_updated_at`` (ISO 8601); bad input is a validation error."""
    if value is None or value == "":
        return None
    text = require_text(value, "expected_updated_at")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(field="expected_updated_at", reason="must be ISO 8601") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def with_expected(svc: WriteService, value: str | None) -> tuple[Any, dict[str, Any]]:
    """The service to call and the ``expected_updated_at`` keyword for a guarded write.

    Only the aggregator checks ``expected_updated_at``; asking for it elsewhere is refused.
    """
    expected = parse_expected(value)
    if expected is None:
        return svc, {}
    return require_aggregator(svc, what="expected_updated_at"), {"expected_updated_at": expected}


def _parse_due(due: str | None, day: LocalDay) -> datetime | None:
    try:
        return parse_when(due, day=day)
    except ValueError as exc:
        raise ValidationError(field="due", reason=DATE_HELP) from exc


def _parse_snooze(snoozed_until: str | None, svc: WriteService) -> datetime | None:
    """The time to snooze until, or None to wake the item; a time that is not ahead is refused."""
    if snoozed_until is None or snoozed_until == "":
        return None
    until = require_when("snoozed_until", snoozed_until, day=svc.local_day)
    if until <= svc.local_day.now():
        raise ValidationError(field="snoozed_until", reason="must be in the future")
    return until


async def _set_archived(
    svc: WriteService, item_id: ItemId, archived: bool, expected_updated_at: str | None
) -> None:
    if archived:
        target, checked = with_expected(svc, expected_updated_at)
        await target.archive_item(item_id, **checked)
        return
    agg = require_aggregator(svc, what="restoring an item")
    await agg.restore_item(item_id, expected_updated_at=parse_expected(expected_updated_at))


async def _check_before_applying(
    svc: WriteService,
    item_id: ItemId,
    *,
    project_id: str | None,
    parent_id: str | None,
    tags: list[str],
) -> None:
    """Refuse an edit whose tags, project or parent are invalid before any field is applied."""
    normalize_tag_names(tags)
    if project_id and (project := as_project_id(project_id)) is not None:
        await svc.get_project(project)
    if parent_id:
        await require_aggregator(svc, what="parent_id").check_parent(item_id, as_item_id(parent_id))


async def _check_overlays(
    svc: WriteService,
    item_id: ItemId,
    *,
    pinned: bool | None,
    priority: str | None,
    plan: str | None,
    repeat: str | None,
    is_task: bool | None,
    done: bool | None,
) -> None:
    """Refuse a pin, priority, plan or repeat that cannot be applied, before any write."""
    if pinned is None and priority is None and plan is None and repeat is None:
        return
    agg = require_aggregator(svc, what="pinned, priority, plan and repeat")
    await require_item(agg, str(item_id))
    if priority is not None:
        priorities.check_priority(priority)
    if plan is not None:
        await plans.check_plan(agg, str(item_id), plan, is_task=is_task, done=done)
    if repeat is not None:
        await recurrence.check_recurrence(agg, str(item_id), repeat, is_task=is_task)


def _provider_ops(
    assignee: str | None,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
) -> list[str]:
    ops = []
    if assignee is not None:
        ops.append("set_assignee")
    if status is not None:
        ops.append("set_remote_status")
    if add_labels:
        ops.append("add_remote_label")
    if remove_labels:
        ops.append("remove_remote_label")
    return ops


async def _check_provider_fields(
    svc: WriteService,
    item_id: ItemId,
    *,
    assignee: str | None,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
    expected: datetime | None,
) -> None:
    """Refuse an assignee, status or label change that cannot be applied, before any write."""
    ops = _provider_ops(assignee, status, add_labels, remove_labels)
    if not ops:
        return
    if status is not None and not status.strip():
        raise ValidationError(field="status", reason="must not be blank")
    added = set(normalize_tag_names(add_labels or []))
    removed = set(normalize_tag_names(remove_labels or []))
    if both := sorted(added & removed):
        raise ValidationError(
            field="add_labels", reason=f"cannot also be in remove_labels: {', '.join(both)}"
        )
    await require_aggregator(svc, what="assignee, status and labels").check_provider_writes(
        item_id, ops, assignee=assignee, expected_updated_at=expected
    )


async def _write_provider_fields(
    agg: AggregatorService,
    item_id: ItemId,
    *,
    assignee: str | None,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
    expected: datetime | None,
    saved: bool,
    warnings: list[str],
) -> None:
    """Push the provider-side fields in order; a failure after earlier writes became a warning.

    A refusal a rule or a stale read causes still raises. A write that failed while nothing was
    saved yet raises too, so the caller sees the same error the dedicated route used to give.
    """
    steps: list[tuple[str, Callable[..., Awaitable[object]], str | None]] = []
    if assignee is not None:
        steps.append(("assignee", agg.set_assignee, assignee or None))
    if status is not None:
        steps.append(("status", agg.set_remote_status, status))
    steps += [(f"add_labels ({x})", agg.add_remote_label, x) for x in add_labels or []]
    steps += [(f"remove_labels ({x})", agg.remove_remote_label, x) for x in remove_labels or []]
    for field, write, value in steps:
        try:
            await write(item_id, value, expected_updated_at=None if saved else expected)
        except (HeldByRuleError, ConflictError):
            raise
        except NotesMCPError as exc:
            if not saved:
                raise
            warnings.append(f"{field} was not changed: {exc}")
        else:
            saved = True


async def update_item_fields(
    svc: WriteService,
    item_id: str,
    *,
    title: str | None,
    body: str | None,
    is_task: bool | None,
    due: str | None,
    project_id: str | None,
    parent_id: str | None,
    add_tags: list[str] | None,
    remove_tags: list[str] | None,
    clear_due: bool,
    clear_project: bool,
    expected_updated_at: str | None,
    archived: bool | None = None,
    done: bool | None = None,
    force: bool = False,
    snoozed_until: str | None = None,
    pinned: bool | None = None,
    priority: str | None = None,
    plan: str | None = None,
    plan_evening: bool = False,
    repeat: str | None = None,
    assignee: str | None = None,
    status: str | None = None,
    add_labels: list[str] | None = None,
    remove_labels: list[str] | None = None,
    warnings: list[str] | None = None,
) -> Item:
    """Change only the supplied fields of ``item_id`` and return the item as it now stands.

    Everything is validated before the first write. Archiving and completion are the changes a
    rule can still refuse (a hold-deletes rule, a note, open blockers), so they are applied first,
    archive then done, and the first one carries the conflict check. Pin, priority, plan and
    repeat are overlays kept on this server; they are applied after the other local fields. The
    provider fields (assignee, status, labels) come last: one that fails after something was
    saved is reported in ``warnings`` instead of undoing or hiding the saved fields.
    """
    notes = warnings if warnings is not None else []
    iid = as_item_id(item_id)
    # Empty string on due / project_id = "clear this field", per the tool
    # description. Sugar for the explicit clear_due / clear_project booleans.
    if due == "":
        clear_due = True
        due = None
    if project_id == "":
        clear_project = True
        project_id = None
    # Only call svc.update_item when a core field actually changed. Otherwise
    # a tag-only edit against a remote item raises ReadOnlyError, and on
    # ItemService it bumps updated_at spuriously (breaks order_by=updated).
    # Parse before changing anything so a bad date cannot leave an edit half applied.
    parsed_due = None if clear_due else _parse_due(due, svc.local_day)
    parsed_snooze = _parse_snooze(snoozed_until, svc)
    expected = parse_expected(expected_updated_at)
    await _check_before_applying(
        svc,
        iid,
        project_id=project_id,
        parent_id=parent_id,
        tags=[*(add_tags or []), *(remove_tags or [])],
    )
    await _check_overlays(
        svc,
        iid,
        pinned=pinned,
        priority=priority,
        plan=plan,
        repeat=repeat,
        is_task=is_task,
        done=done,
    )
    provider_fields = bool(_provider_ops(assignee, status, add_labels, remove_labels))
    await _check_provider_fields(
        svc,
        iid,
        assignee=assignee,
        status=status,
        add_labels=add_labels,
        remove_labels=remove_labels,
        expected=expected,
    )
    saved = False
    if archived is not None:
        saved = True
        await _set_archived(svc, iid, archived, expected_updated_at)
        expected, expected_updated_at = None, None  # that write carried the check
    if done is not None:
        saved = True
        target, checked = with_expected(svc, expected_updated_at)
        if done:
            await target.mark_done(iid, force=force, **checked)
        else:
            await target.mark_undone(iid, **checked)
        expected = None  # that write carried the check, and the row has moved on since
    core_fields = title is not None or body is not None or is_task is not None
    if expected is not None and (core_fields or not provider_fields):
        # Verify against the current row up front so a stale caller changes nothing at all.
        agg = require_aggregator(svc, what="expected_updated_at")
        await agg.update_item(
            iid, title=title, body=body, is_task=is_task, expected_updated_at=expected
        )
        saved, expected = True, None
    elif core_fields:
        await svc.update_item(iid, title=title, body=body, is_task=is_task)
        saved = True
    if due is not None or clear_due:
        await svc.set_due(iid, parsed_due)
    if project_id is not None or clear_project:
        await svc.set_project(iid, None if clear_project else as_project_id(project_id))
    if parent_id is not None:
        await require_aggregator(svc, what="parent_id").set_parent(
            iid, as_item_id(parent_id) if parent_id else None
        )
    if add_tags:
        await svc.add_tags(iid, list(add_tags))
    if remove_tags:
        await svc.remove_tags(iid, list(remove_tags))
    if parsed_snooze is not None:
        await svc.snooze(iid, parsed_snooze)
    elif snoozed_until == "":
        await svc.unsnooze(iid)
    if pinned is not None or priority is not None or plan is not None or repeat is not None:
        agg = require_aggregator(svc, what="pinned, priority, plan and repeat")
        if pinned is not None:
            await (pins.pin if pinned else pins.unpin)(agg, item_id)
        if priority is not None:
            await priorities.set_priority(agg, item_id, priority)
        if plan is not None:
            await plans.set_plan(agg, item_id, plan, evening=plan_evening)
        if repeat is not None:
            await recurrence.set_recurrence(agg, item_id, repeat)
    if provider_fields:
        saved = saved or any(
            (
                due is not None,
                clear_due,
                project_id is not None,
                clear_project,
                parent_id is not None,
                bool(add_tags),
                bool(remove_tags),
                snoozed_until is not None,
                pinned is not None,
                priority is not None,
                plan is not None,
                repeat is not None,
            )
        )
        await _write_provider_fields(
            require_aggregator(svc, what="assignee, status and labels"),
            iid,
            assignee=assignee,
            status=status,
            add_labels=add_labels,
            remove_labels=remove_labels,
            expected=expected,
            saved=saved,
            warnings=notes,
        )
    # Every change above is already persisted; return the item as it now stands.
    return (await svc.get_item(iid)).item
