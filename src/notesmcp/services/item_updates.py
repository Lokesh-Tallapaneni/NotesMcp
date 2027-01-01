"""Editing an item: parse and validate every supplied field, then apply the changes in order."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Any, Final, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import DATE_HELP, parse_when, require_when
from notesmcp.core.errors import (
    ConflictError,
    HeldByRuleError,
    NotesMCPError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.core.ids import ItemId, as_item_id, as_project_id
from notesmcp.core.models import LOCAL_SOURCE, Item, normalize_tag_names, require_text
from notesmcp.core.sections import BodyAction, changed_part, edit_text, read_sections
from notesmcp.services import pins, plans, priorities, recurrence
from notesmcp.services._shared import require_item
from notesmcp.services.markdown import toggle_task_line

# What an edit, done or refused, shows of its section; a longer one is read with get_item.
_SECTION_CHARS: Final = 4_000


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


class ExpectedKwargs(TypedDict, total=False):
    """The keyword a guarded write takes, absent when the caller sent no version."""

    expected_updated_at: datetime


def expected_kwargs(value: str | None) -> ExpectedKwargs:
    """The ``expected_updated_at`` keyword for a guarded write; none when nothing was sent."""
    expected = parse_expected(value)
    return {} if expected is None else {"expected_updated_at": expected}


def _parse_due(due: str | None, day: LocalDay) -> datetime | None:
    try:
        return parse_when(due, day=day)
    except ValueError as exc:
        raise ValidationError(field="due", reason=DATE_HELP) from exc


def _parse_snooze(snoozed_until: str | None, svc: AggregatorService) -> datetime | None:
    """The time to snooze until, or None to wake the item; a time that is not ahead is refused."""
    if snoozed_until is None:
        return None
    until = require_when("snoozed_until", snoozed_until, day=svc.local_day)
    if until <= svc.local_day.now():
        raise ValidationError(field="snoozed_until", reason="must be in the future")
    return until


async def _set_archived(
    svc: AggregatorService, item_id: ItemId, archived: bool, expected_updated_at: str | None
) -> None:
    if archived:
        await svc.archive_item(item_id, **expected_kwargs(expected_updated_at))
        return
    await svc.restore_item(item_id, expected_updated_at=parse_expected(expected_updated_at))


async def _check_before_applying(
    svc: AggregatorService,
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
        await svc.check_parent(item_id, as_item_id(parent_id))


async def _check_overlays(
    svc: AggregatorService,
    item_id: ItemId,
    *,
    pinned: bool | None,
    overlays: Mapping[str, str | None],
    is_task: bool | None,
    done: bool | None,
) -> None:
    """Refuse a pin, priority, plan or repeat that cannot be applied, before any write.

    ``overlays`` holds the priority, plan and repeat being changed; ``None`` clears one.
    """
    if pinned is None and not overlays:
        return
    await require_item(svc, str(item_id))
    if "priority" in overlays:
        priorities.check_priority(overlays["priority"])
    if "plan" in overlays:
        await plans.check_plan(svc, str(item_id), overlays["plan"], is_task=is_task, done=done)
    if "repeat" in overlays:
        await recurrence.check_recurrence(svc, str(item_id), overlays["repeat"], is_task=is_task)


def _provider_ops(
    assignee: str | None,
    unassign: bool,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
) -> list[str]:
    ops = []
    if assignee is not None or unassign:
        ops.append("set_assignee")
    if status is not None:
        ops.append("set_remote_status")
    if add_labels:
        ops.append("add_remote_label")
    if remove_labels:
        ops.append("remove_remote_label")
    return ops


async def _check_provider_fields(
    svc: AggregatorService,
    item_id: ItemId,
    *,
    assignee: str | None,
    unassign: bool,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
    expected: datetime | None,
) -> None:
    """Refuse an assignee, status or label change that cannot be applied, before any write."""
    ops = _provider_ops(assignee, unassign, status, add_labels, remove_labels)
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
    await svc.check_provider_writes(item_id, ops, assignee=assignee, expected_updated_at=expected)


CLEARABLE: Final = frozenset(
    {"due", "project_id", "parent_id", "snoozed_until", "priority", "plan", "repeat", "assignee"}
)


# The fields whose old clearing word was "none"; elsewhere "none" is an ordinary value.
_NONE_WAS_CLEAR: Final = frozenset({"priority", "plan", "repeat"})


def fields_to_clear(sent: frozenset[str], values: Mapping[str, object]) -> frozenset[str]:
    """The fields a merge patch clears: the ones sent as JSON ``null``.

    ``null`` on a field that cannot be empty is refused, and so are the old clearing spellings
    (``""`` and ``"none"``), so a caller learns the one rule instead of having it half work.
    """
    cleared = set()
    for name, value in values.items():
        if name not in sent:
            continue
        if value is None:
            if name not in CLEARABLE:
                raise ValidationError(field=name, reason="cannot be null")
            cleared.add(name)
        elif name in CLEARABLE and isinstance(value, str):
            blank = not value.strip()
            if blank or (name in _NONE_WAS_CLEAR and value.strip().lower() == "none"):
                raise ValidationError(field=name, reason="send null to clear it")
    return frozenset(cleared)


class _Steps:
    """The writes of one edit, applied in order; a failure after a saved write becomes a warning.

    A refusal a rule or a stale read causes still raises. A write that failed while nothing was
    saved yet raises too, so the caller sees the same error the dedicated route used to give.
    """

    def __init__(self, warnings: list[str]) -> None:
        self.warnings = warnings
        self.saved = False

    async def run(self, field: str, write: Callable[[], Awaitable[object]]) -> None:
        try:
            await write()
        except (HeldByRuleError, ConflictError):
            raise
        except NotesMCPError as exc:
            if not self.saved:
                raise
            self.warnings.append(f"{field} was not changed: {exc}")
        else:
            self.saved = True


async def _write_provider_fields(
    agg: AggregatorService,
    item_id: ItemId,
    *,
    assignee: str | None,
    unassign: bool,
    status: str | None,
    add_labels: list[str] | None,
    remove_labels: list[str] | None,
    expected: datetime | None,
    steps: _Steps,
) -> None:
    """Push the provider-side fields in order; only the first write carries the conflict check."""
    writes: list[tuple[str, Callable[..., Awaitable[object]], str | None]] = []
    if assignee is not None or unassign:
        writes.append(("assignee", agg.set_assignee, assignee))
    if status is not None:
        writes.append(("status", agg.set_remote_status, status))
    writes += [(f"add_labels ({x})", agg.add_remote_label, x) for x in add_labels or []]
    writes += [(f"remove_labels ({x})", agg.remove_remote_label, x) for x in remove_labels or []]
    for field, write, value in writes:
        checked = None if steps.saved else expected
        await steps.run(field, partial(write, item_id, value, expected_updated_at=checked))


async def update_item_fields(
    svc: AggregatorService,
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
    expected_updated_at: str | None,
    clear: frozenset[str] = frozenset(),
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
    provider fields (assignee, status, labels) come last. Any step that fails after an earlier
    one was saved is named in ``warnings`` and the rest still apply, so the caller learns what was
    saved instead of getting an error that hides it.
    """
    notes = warnings if warnings is not None else []
    iid = as_item_id(item_id)
    clear_due, clear_project = "due" in clear, "project_id" in clear
    # The overlays and the assignee are written with None meaning "clear".
    overlays = {
        name: (None if name in clear else value)
        for name, value in (("priority", priority), ("plan", plan), ("repeat", repeat))
        if name in clear or value is not None
    }
    unassign = "assignee" in clear
    # Only call svc.update_item when a core field actually changed. Otherwise
    # a tag-only edit against a remote item raises ReadOnlyError.
    # Parse before changing anything so a bad date cannot leave an edit half applied.
    if is_task is False and done:
        raise ValidationError(
            field="done", reason="Only tasks can be marked done; a note cannot be done."
        )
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
    await _check_overlays(svc, iid, pinned=pinned, overlays=overlays, is_task=is_task, done=done)
    provider_fields = bool(_provider_ops(assignee, unassign, status, add_labels, remove_labels))
    await _check_provider_fields(
        svc,
        iid,
        assignee=assignee,
        unassign=unassign,
        status=status,
        add_labels=add_labels,
        remove_labels=remove_labels,
        expected=expected,
    )
    steps = _Steps(notes)
    if archived is not None:
        await steps.run("archived", partial(_set_archived, svc, iid, archived, expected_updated_at))
        expected, expected_updated_at = None, None  # that write carried the check

    async def apply_done(check: str | None) -> None:
        checked = expected_kwargs(check)
        if done:
            await steps.run("done", partial(svc.mark_done, iid, force=force, **checked))
        else:
            await steps.run("done", partial(svc.mark_undone, iid, **checked))

    # A note turned into a task in this edit is a task before it is marked done or reopened.
    done_first = done is not None and is_task is not True
    if done_first:
        await apply_done(expected_updated_at)
        expected = None  # that write carried the check, and the row has moved on since
    core_fields = title is not None or body is not None or is_task is not None
    core_names = ", ".join(
        name
        for name, value in (("title", title), ("body", body), ("is_task", is_task))
        if value is not None
    )
    # Pin, priority, plan and repeat move the version, so a later provider write cannot carry it.
    moves_version = pinned is not None or bool(overlays)
    if expected is not None and (core_fields or moves_version or not provider_fields):
        # Verify against the current row up front so a stale caller changes nothing at all.
        check = partial(
            svc.update_item,
            iid,
            title=title,
            body=body,
            is_task=is_task,
            expected_updated_at=expected,
        )
        await steps.run(core_names or "expected_updated_at", check)
        expected = None
    elif core_fields:
        await steps.run(
            core_names, partial(svc.update_item, iid, title=title, body=body, is_task=is_task)
        )
    if done is not None and not done_first:
        await apply_done(None)  # the core write just above carried the check
    if due is not None or clear_due:
        await steps.run("due", partial(svc.set_due, iid, parsed_due))
    if project_id is not None or clear_project:
        project = None if clear_project else as_project_id(project_id)
        await steps.run("project_id", partial(svc.set_project, iid, project))
    if parent_id is not None or "parent_id" in clear:
        parent = as_item_id(parent_id) if parent_id is not None else None
        await steps.run("parent_id", partial(svc.set_parent, iid, parent))
    if add_tags:
        await steps.run("add_tags", partial(svc.add_tags, iid, list(add_tags)))
    if remove_tags:
        await steps.run("remove_tags", partial(svc.remove_tags, iid, list(remove_tags)))
    if parsed_snooze is not None:
        await steps.run("snoozed_until", partial(svc.snooze, iid, parsed_snooze))
    elif "snoozed_until" in clear:
        await steps.run("snoozed_until", partial(svc.unsnooze, iid))
    if pinned is not None:
        await steps.run("pinned", partial(pins.pin if pinned else pins.unpin, svc, item_id))
    if "priority" in overlays:
        level = overlays["priority"]
        await steps.run("priority", partial(priorities.set_priority, svc, item_id, level))
    if "plan" in overlays:
        day = overlays["plan"]
        await steps.run("plan", partial(plans.set_plan, svc, item_id, day, evening=plan_evening))
    if "repeat" in overlays:
        rule = overlays["repeat"]
        await steps.run("repeat", partial(recurrence.set_recurrence, svc, item_id, rule))
    if provider_fields:
        await _write_provider_fields(
            svc,
            iid,
            assignee=assignee,
            unassign=unassign,
            status=status,
            add_labels=add_labels,
            remove_labels=remove_labels,
            expected=expected,
            steps=steps,
        )
    # Every change above is already persisted; return the item as it now stands.
    return (await svc.get_item(iid)).item


@dataclass(frozen=True, slots=True)
class BodyEdit:
    """The edited item, and the section of its body that changed."""

    item: Item
    changed: str


async def edit_body(
    svc: AggregatorService,
    item_id: ItemId,
    action: BodyAction,
    text: str,
    *,
    expected: datetime,
    section: str | None = None,
    find: str | None = None,
    replace_all: bool = False,
) -> BodyEdit:
    """Change one part of a local item's body as the caller read it, and keep the rest."""
    current = (await svc.get_item(item_id)).item
    if current.source != LOCAL_SOURCE:
        raise ValidationError(
            field="item_id",
            reason=f"only local items take edit_body; send a {current.source} item's whole body "
            "with update_item",
        )
    if current.updated_at != expected:
        raise await _stale_edit(current, section)
    body = await asyncio.to_thread(
        partial(
            edit_text,
            current.body,
            action,
            text,
            section=section,
            find=find,
            replace_all=replace_all,
        )
    )
    try:
        item = await svc.update_item(item_id, body=body, expected_updated_at=expected)
    except StaleWriteError as stale:
        raise await _stale_edit((await svc.get_item(item_id)).item, section) from stale
    changed = await asyncio.to_thread(
        changed_part, current.body, item.body, section, _SECTION_CHARS
    )
    return BodyEdit(item, changed)


async def _stale_edit(current: Item, section: str | None) -> StaleWriteError:
    """The refusal of an edit to an older version, with the section as it stands now so the
    caller can retry without another read."""
    shown: dict[str, Any] = {}
    if section is not None:
        try:
            text = await asyncio.to_thread(read_sections, current.body, [section])
        except ValidationError:
            shown = {"current_section": None}
        else:
            shown = {"current_section": text[:_SECTION_CHARS]}
            if len(text) > _SECTION_CHARS:
                shown["current_section_truncated"] = True
    return StaleWriteError(
        resource_id=str(current.id),
        current_updated_at=current.updated_at.isoformat(),
        current=shown,
    )


async def toggle_body_task(
    svc: AggregatorService, item_id: ItemId, line: int, checked: bool, expected: datetime
) -> Item:
    """Set the Markdown checkbox on a 0-based body ``line`` of the note as the caller read it.

    A line number names a checkbox only in the version it was read from, so a note changed since
    is refused (stale) before the line is looked at, never ticked on whatever line moved there.
    """
    current = (await svc.get_item(item_id)).item
    if current.updated_at != expected:
        raise StaleWriteError(
            resource_id=str(item_id), current_updated_at=current.updated_at.isoformat()
        )
    updated = toggle_task_line(current.body, line, checked)
    return await svc.set_body(item_id, updated, expected_updated_at=expected)
