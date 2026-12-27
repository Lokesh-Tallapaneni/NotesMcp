"""One action on many records of a type: set a field, archive, restore or delete."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.bulk import BulkItemResult, BulkResult
from notesmcp.core import limits
from notesmcp.core.errors import HeldByRuleError, NotesMCPError, ValidationError
from notesmcp.core.records import FieldKind, RecordTypeDef
from notesmcp.services._shared import require_project
from notesmcp.services.record_changes import delete_logged
from notesmcp.services.record_reads import RecordFilter, matching_records
from notesmcp.services.record_types import TypeHandle, require_type
from notesmcp.services.records import guard_record, referrer_refusal, set_archived, write_locked

BulkAction = Literal["set_field", "archive", "restore", "delete"]
MAX_RECORDS = limits.MAX_BULK_IDS
BATCH = 100
# Deleting records that point at each other: each pass removes the ones nothing points at any
# more, so a chain inside the selection goes in order; a longer chain keeps its tail as in_use.
_DELETE_PASSES = 10
_NOT_FOUND = "No record of this type has this id."
_UNSETTABLE = frozenset({FieldKind.LIST, FieldKind.OBJECT})
_HELD_OPS: dict[str, str] = {"archive": "archive_record", "delete": "delete_record"}

_Apply = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]


def _settable(definition: RecordTypeDef, field: str | None) -> str:
    """The field a set_field changes: one value per record, so not a list, object or many-ref."""
    if not field:
        raise ValidationError(field="field", reason="required for action=set_field")
    found = definition.field(field)
    if found is None:
        names = ", ".join(f.name for f in definition.fields)
        raise ValidationError(field="field", reason=f"no field {field!r}; the fields are {names}")
    if found.kind in _UNSETTABLE or found.many:
        raise ValidationError(
            field="field", reason=f"{field} holds several values; edit it on each record"
        )
    return field


def _check_choice(
    action: str, ids: Sequence[str] | None, by_filter: bool, field: str | None
) -> None:
    if (ids is None) == (not by_filter):
        raise ValidationError(field="ids", reason="send exactly one of ids or filters")
    if ids is not None and len(ids) > MAX_RECORDS:
        raise ValidationError(field="ids", reason=f"at most {MAX_RECORDS} records at once")
    if action != "set_field" and field is not None:
        raise ValidationError(field="field", reason="only for action=set_field")


async def _picked(
    agg: AggregatorService,
    handle: TypeHandle,
    ids: Sequence[str] | None,
    filters: Sequence[RecordFilter],
    q: str | None,
    include_archived: bool,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The records to change, and the ids that name no record of this type."""
    if ids is None:
        found = await matching_records(
            agg, handle, filters, q, include_archived=include_archived, limit=MAX_RECORDS + 1
        )
        if len(found) > MAX_RECORDS:
            raise ValidationError(
                field="filters",
                reason=f"bulk operation exceeds limit ({MAX_RECORDS}); narrow your filter",
            )
        return found, []
    wanted = list(dict.fromkeys(ids))
    found_by_id = {str(r["id"]): r for r in await agg.cache.records.get_records_by_ids(wanted)}
    records: list[dict[str, Any]] = []
    missing: list[str] = []
    for record_id in wanted:
        record = found_by_id.get(record_id)
        if record is None or record["type_id"] != handle.row["id"]:
            missing.append(record_id)
        else:
            records.append(record)
    return records, missing


def _failed(record_id: str, error: NotesMCPError) -> BulkItemResult:
    return BulkItemResult(
        item_id=record_id,
        source="",
        ok=False,
        error=error.code,
        message=str(error),
        details=error.details() or None,
    )


async def _each(
    agg: AggregatorService,
    records: list[dict[str, Any]],
    apply: _Apply,
    *,
    begin: Callable[[], Awaitable[None]] | None = None,
) -> list[BulkItemResult]:
    """Apply to every record in batches; a refused record is left whole and the rest go on.
    ``begin`` runs at the start of each batch's transaction (reading what the batch needs)."""
    results: list[BulkItemResult] = []
    for start in range(0, len(records), BATCH):
        async with agg.cache.transaction():
            if begin is not None:
                try:
                    await begin()
                except NotesMCPError as error:
                    # The type went away between batches: the records not reached yet are
                    # refused with that reason; the batches already done keep their results.
                    results.extend(_failed(str(r["id"]), error) for r in records[start:])
                    return results
            for record in records[start : start + BATCH]:
                record_id = str(record["id"])
                try:
                    # A savepoint: a record refused part-way leaves nothing of itself behind.
                    async with agg.cache.transaction():
                        previous = await apply(record)
                except NotesMCPError as error:
                    results.append(_failed(record_id, error))
                    continue
                results.append(
                    BulkItemResult(item_id=record_id, source="", ok=True, previous=previous)
                )
    return results


async def _delete_all(
    agg: AggregatorService, records: list[dict[str, Any]]
) -> list[BulkItemResult]:
    """Delete each record nothing points at; one still in use is reported with its referrers."""
    outcome: dict[str, BulkItemResult] = {}
    pending = records
    for _ in range(_DELETE_PASSES):
        still: list[dict[str, Any]] = []
        for start in range(0, len(pending), BATCH):
            # A transaction per batch, as the other bulk actions: the writer is never held for
            # the whole selection (up to 1,000 records) at once.
            async with agg.cache.transaction():
                for record in pending[start : start + BATCH]:
                    record_id = str(record["id"])
                    refusal = await referrer_refusal(agg, record_id)
                    if refusal is not None:
                        outcome[record_id] = _failed(record_id, refusal)
                        still.append(record)
                        continue
                    try:
                        # A savepoint, as _each: batches commit on their own, so one record that
                        # fails is refused in the results and never turns the run into an error.
                        async with agg.cache.transaction():
                            await delete_logged(agg, record_id)
                    except NotesMCPError as error:
                        outcome[record_id] = _failed(record_id, error)
                        continue
                    outcome[record_id] = BulkItemResult(item_id=record_id, source="", ok=True)
        if len(still) in (0, len(pending)):
            break
        pending = still
    return [outcome[str(r["id"])] for r in records]


def _setter(
    agg: AggregatorService, project_id: str, type_name: str, field: str, value: Any, author: str
) -> tuple[_Apply, Callable[[], Awaitable[None]]]:
    """The write for each record, and the read of the type each batch begins with: once per
    batch, not per record, and never stale across batches (a type edit may land between them)."""
    handle: list[TypeHandle] = []

    async def begin() -> None:
        handle[:] = [await require_type(agg, project_id, type_name)]

    async def apply(record: dict[str, Any]) -> dict[str, Any]:
        before = record["data"].get(field)
        await write_locked(
            agg,
            project_id,
            type_name,
            {field: value},
            str(record["id"]),
            False,
            author,
            handle=handle[0],
        )
        return {field: before}

    return apply, begin


def _archiver(agg: AggregatorService, archived: bool) -> _Apply:
    async def apply(record: dict[str, Any]) -> dict[str, Any]:
        before = bool(record["archived"])
        await set_archived(agg, record, archived)
        return {"archived": before}

    return apply


async def bulk_records(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    action: BulkAction,
    *,
    ids: Sequence[str] | None = None,
    filters: Sequence[RecordFilter] | None = None,
    q: str | None = None,
    include_archived: bool = False,
    field: str | None = None,
    value: Any = None,
    author: str,
) -> BulkResult:
    """One action on the records named by ``ids`` or matched by ``filters``/``q``.

    Each record changes completely or not at all; one refused (a rule break, a key clash, a
    record still in use, an agent rule) is reported in its result and the rest still apply.
    ``previous`` holds what a set_field or archive replaced, so a caller can put it back.
    """
    started = time.monotonic()
    await require_project(agg, project_id, "write")
    handle = await require_type(agg, project_id, type_name)
    _check_choice(action, ids, filters is not None or q is not None, field)
    settable = _settable(handle.definition, field) if action == "set_field" else ""
    records, missing = await _picked(
        agg, handle, ids, filters or (), q, include_archived or action == "restore"
    )
    held: HeldByRuleError | None = None
    if action in _HELD_OPS and records:
        try:
            await guard_record(agg, _HELD_OPS[action], f"record_type:{handle.row['id']}")
        except HeldByRuleError as error:
            held = error
    if held is not None:
        results = [_failed(str(r["id"]), held) for r in records]
    elif action == "delete":
        results = await _delete_all(agg, records)
    elif action == "set_field":
        apply, begin = _setter(agg, project_id, type_name, settable, value, author)
        results = await _each(agg, records, apply, begin=begin)
    else:
        results = await _each(agg, records, _archiver(agg, action == "archive"))
    results.extend(
        BulkItemResult(item_id=i, source="", ok=False, error="not_found", message=_NOT_FOUND)
        for i in missing
    )
    applied = sum(1 for r in results if r.ok)
    if applied:
        agg.announce_record_change(project_id)
    return BulkResult(
        matched=len(results),
        applied=applied,
        skipped=len(results) - applied,
        duration_ms=int((time.monotonic() - started) * 1000),
        results=tuple(results),
    )


__all__ = ["MAX_RECORDS", "BulkAction", "bulk_records"]
