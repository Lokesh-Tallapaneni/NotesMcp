"""Writing records: validation, reference checks, the unique key, upsert, deletes and links."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import guard
from notesmcp.aggregator.write_gate import check_expected
from notesmcp.core import limits
from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import parse_when
from notesmcp.core.errors import (
    ConflictError,
    NotFoundError,
    RecordValidationError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.core.models import LinkType
from notesmcp.core.record_model import RecordResult, resolve_datetimes, validate_record
from notesmcp.core.record_values import DATETIME_EXAMPLE, RuleError, utc_text
from notesmcp.core.records import FieldDef, FieldKind, RecordError, RecordTypeDef, normalize_key
from notesmcp.security import scope
from notesmcp.services import record_changes, record_history
from notesmcp.services._shared import require_item, require_project
from notesmcp.services.record_reader import record_titles
from notesmcp.services.record_types import TypeHandle, require_type

MAX_DEPENDENTS_SHOWN = 10


@dataclass(slots=True, frozen=True)
class WriteResult:
    """The stored record, whether this call created it, and any reported violations."""

    record: dict[str, Any]
    created: bool
    violations: tuple[dict[str, Any], ...]


def _encode(data: Mapping[str, Any], what: str) -> str:
    try:
        text = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    except RecursionError as exc:
        expected = f"at most {limits.MAX_RECORD_BYTES} bytes and shallow nesting"
        raise RecordValidationError.single(what, "too_large", expected) from exc
    except (TypeError, ValueError) as exc:
        raise RecordValidationError.single(what, "invalid_json", "plain JSON values") from exc
    size = len(text.encode())
    if size > limits.MAX_RECORD_BYTES:
        expected = f"at most {limits.MAX_RECORD_BYTES} bytes"
        raise RecordValidationError.single(what, "too_large", expected, f"{size} bytes")
    return text


def _merge(existing: Mapping[str, Any], values: Mapping[str, Any]) -> dict[str, Any]:
    """Overlay ``values`` on the stored data; a null clears the field."""
    merged = {**existing, **values}
    return {name: value for name, value in merged.items() if value is not None}


def _reference_ids(
    definition: RecordTypeDef, data: Mapping[str, Any]
) -> list[tuple[FieldDef, str, str]]:
    """Each reference value as (field, path, id); non-string values are left to the validator."""
    found: list[tuple[FieldDef, str, str]] = []
    for field in definition.fields:
        value = data.get(field.name)
        if field.kind is FieldKind.REFERENCE:
            values = value if field.many and isinstance(value, list) else [value]
            many = field.many and isinstance(value, list)
        elif field.kind is FieldKind.LIST and field.item and field.item.kind is FieldKind.REFERENCE:
            values, many = (value if isinstance(value, list) else []), True
        else:
            continue
        for index, target in enumerate(values):
            if isinstance(target, str) and target:
                path = f"{field.name}[{index}]" if many else field.name
                found.append((field, path, target))
    return found


async def _reference_errors(
    agg: AggregatorService, project_id: str, definition: RecordTypeDef, data: Mapping[str, Any]
) -> list[RecordError]:
    errors: list[RecordError] = []
    refs = list(_reference_ids(definition, data))
    # Every target and its type in one read each, however many references there are; a
    # reference repeated in a list is read once.
    wanted = list(dict.fromkeys(target_id for _, _, target_id in refs))
    targets = {str(r["id"]): r for r in await agg.cache.records.get_records_by_ids(wanted)}
    types = {
        str(t["id"]): t
        for t in await agg.cache.records.get_record_types_by_ids(
            [str(r["type_id"]) for r in targets.values()]
        )
    }
    for field, path, target_id in refs:
        target = targets.get(target_id)
        target_type = types.get(str(target["type_id"])) if target else None
        # A record of an archived type is not of the live type that now has its name.
        name = target_type["name"] if target_type else ""
        if target_type and target_type["archived"]:
            name = f"{name} (archived type)"
        if target is None or target["project_id"] != project_id:
            errors.append(RecordError(path, "reference_not_found", "an existing record", target_id))
            continue
        declared = field.item.target_type if field.kind is FieldKind.LIST and field.item else None
        declared = declared or field.target_type
        if declared is not None and name.lower() != declared.lower():
            errors.append(RecordError(path, "reference_wrong_type", declared, name))
    return errors


async def _require_record(
    agg: AggregatorService, record_id: str, handle: TypeHandle, project_id: str
) -> dict[str, Any]:
    record = await agg.cache.records.get_record(record_id)
    if (
        record is None
        or record["type_id"] != handle.row["id"]
        or record["project_id"] != project_id
    ):
        raise NotFoundError(f"record not found: {record_id}")
    return record


async def _locate(
    agg: AggregatorService,
    handle: TypeHandle,
    project_id: str,
    values: Mapping[str, Any],
    record_id: str | None,
    upsert: bool,
) -> dict[str, Any] | None:
    """The record this write targets: by id, by unique key for an upsert, or none to create."""
    existing: dict[str, Any] | None
    if record_id is not None:
        existing = await _require_record(agg, record_id, handle, project_id)
    elif upsert:
        key = normalize_key(handle.definition, values)
        if key is None:
            raise RecordValidationError.single(
                "upsert", "key_required", "a unique key with every key field set"
            )
        existing = await agg.cache.records.find_record_by_key(handle.row["id"], key)
    else:
        return None
    if existing is not None and existing["archived"]:
        archived_id = str(existing["id"])
        title = (await record_titles(agg, [archived_id]))[archived_id]
        raise ConflictError(
            f"{handle.row['name']} {title!r} is archived; restore it first",
            details={"existing_id": archived_id},
        )
    return existing


async def _persist(
    agg: AggregatorService,
    handle: TypeHandle,
    project_id: str,
    existing: dict[str, Any] | None,
    stored: dict[str, Any],
    key_norm: str | None,
    author: str,
) -> dict[str, Any]:
    data_json = _encode(stored, "values")
    version = int(handle.row["version"])
    refs = sorted({(f.name, target) for f, _, target in _reference_ids(handle.definition, stored)})
    if existing is not None:
        record = await agg.cache.records.update_record(
            existing["id"], data_json=data_json, key_norm=key_norm, validated_version=version
        )
    else:
        record = await agg.cache.records.insert_record(
            type_id=handle.row["id"],
            project_id=project_id,
            data_json=data_json,
            key_norm=key_norm,
            author=author,
            validated_version=version,
        )
    await agg.cache.records.replace_record_refs(record["id"], refs)
    before = existing["data"] if existing is not None else {}
    await record_changes.log_change(
        agg,
        record["id"],
        "update" if existing is not None else "create",
        record_changes.field_diff(before, stored),
    )
    return record


def _datetime_resolver(day: LocalDay) -> Callable[[str], str]:
    """Read a datetime written without an offset, or in words ("fri 3pm"), in the server's zone."""

    def resolve(text: str) -> str:
        try:
            when = parse_when(text, day=day)
        except ValueError:
            when = None
        if when is None:
            raise RuleError("datetime", f"{DATETIME_EXAMPLE}, or words such as 'fri 3pm'")
        wall = when.replace(tzinfo=None)
        if when.astimezone(UTC).astimezone(day.zone).replace(tzinfo=None) != wall:
            # A clock-change gap: this wall time never happens in the zone.
            raise RuleError("datetime", f"a time that exists in {day.zone_name}")
        return utc_text(when)

    return resolve


async def write_locked(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    values: Mapping[str, Any],
    record_id: str | None,
    upsert: bool,
    author: str,
    expected_updated_at: datetime | None = None,
    *,
    handle: TypeHandle | None = None,
) -> WriteResult:
    """``handle``: the type, when the caller has just read it (a bulk batch)."""
    handle = handle or await require_type(agg, project_id, type_name)
    definition = handle.definition
    _encode(values, "values")
    existing = await _locate(agg, handle, project_id, values, record_id, upsert)
    if expected_updated_at is not None and existing is None:
        raise ValidationError(
            field="expected_updated_at", reason="applies only to a record that already exists"
        )
    check_expected(existing, expected_updated_at, "record")
    if upsert and record_id is None and existing is not None:
        # The key matched, so the stored spelling stays; only an update by id renames a key.
        values = {k: v for k, v in values.items() if k not in definition.key_fields}
    merged = _merge(existing["data"] if existing else {}, values)
    merged, unresolved = resolve_datetimes(
        definition.fields, merged, _datetime_resolver(agg.local_day)
    )
    result = validate_record(definition, merged, model=handle.model)
    if unresolved:
        # The resolver's own reason (words it could not read, a time that does not exist) is
        # more useful than the model's generic one for the same value.
        paths = {e.path for e in unresolved}
        errors = (*unresolved, *(e for e in result.errors if e.path not in paths))
        result = RecordResult(values=result.values, errors=errors)
    reference_errors = await _reference_errors(agg, project_id, definition, merged)
    hard = [e for e in result.errors if e.rule == "unknown_field"]
    reportable = [e for e in result.errors if e.rule != "unknown_field"]
    blocking = [*hard, *reference_errors] + (reportable if definition.mode == "enforce" else [])
    if blocking:
        raise RecordValidationError([e.as_dict() for e in blocking])
    violations = tuple(e.as_dict() for e in reportable)
    stored = result.values
    key_norm = normalize_key(definition, stored)
    if existing is not None and stored == existing["data"] and key_norm == existing["key_norm"]:
        return WriteResult(existing, False, violations)
    if key_norm is not None and (existing is None or key_norm != existing["key_norm"]):
        clash = await agg.cache.records.find_record_by_key(handle.row["id"], key_norm)
        if clash is not None and (existing is None or clash["id"] != existing["id"]):
            clash_id = str(clash["id"])
            title = (await record_titles(agg, [clash_id]))[clash_id]
            raise ConflictError(
                f"a {handle.row['name']} with this key already exists ({title!r}); "
                "open it and edit it instead",
                details={"existing_id": clash_id, "existing_title": title},
            )
    record = await _persist(agg, handle, project_id, existing, stored, key_norm, author)
    await agg.cache.records.set_record_violations(
        record["id"], handle.row["id"], int(handle.row["version"]), list(violations)
    )
    return WriteResult(record, existing is None, violations)


async def _write_once(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    values: Mapping[str, Any],
    record_id: str | None,
    upsert: bool,
    author: str,
    expected_updated_at: datetime | None = None,
) -> WriteResult:
    """One write, read-check-store inside a single transaction so concurrent writes serialize.

    A write in flight, like an item write: a database handoff waits for it, or refuses it
    while handing over.
    """
    async with agg.cache.claim_write(), agg.cache.transaction():
        scope.require_key_checked_in(agg.cache.get_ownership_epoch())
        return await write_locked(
            agg, project_id, type_name, values, record_id, upsert, author, expected_updated_at
        )


async def write_record(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    values: Mapping[str, Any],
    *,
    record_id: str | None = None,
    upsert: bool = False,
    author: str,
    expected_updated_at: datetime | None = None,
) -> WriteResult:
    """Create, update (by id) or upsert (by unique key) one record; ``values`` is a patch.

    ``expected_updated_at`` refuses the write with a stale-write 409 if the record changed since.
    """
    await require_project(agg, project_id, "write")
    try:
        try:
            result = await _write_once(
                agg, project_id, type_name, values, record_id, upsert, author, expected_updated_at
            )
        except StaleWriteError:
            raise
        except ConflictError:
            if not upsert or record_id is not None:
                raise
            # Another call took the key between our lookup and insert: join the record it made.
            result = await _write_once(
                agg, project_id, type_name, values, record_id, upsert, author, expected_updated_at
            )
    except RecordValidationError as exc:
        await record_history.log_failure(
            agg,
            project_id,
            type_name,
            values,
            record_id=record_id,
            upsert=upsert,
            errors=exc.errors,
            author=author,
        )
        raise
    agg.announce_record_change(project_id, str(result.record["id"]))
    return result


async def _require_any_record(agg: AggregatorService, record_id: str) -> dict[str, Any]:
    missing = f"record not found: {record_id}"
    record = await agg.cache.records.get_record(record_id)
    if record is None:
        raise NotFoundError(missing)
    scope.require_project(record["project_id"], "write", missing=missing)
    return record


async def guard_record(agg: AggregatorService, op: str, target: str) -> None:
    """Hold an agent's record archive or delete when the owner's rule says so."""
    await guard(agg.cache, op, item_id=target, synced=False, is_note=False)


async def set_archived(agg: AggregatorService, record: dict[str, Any], archived: bool) -> None:
    """Archive or restore one read record and log it; nothing when it already is. Call it in a
    write block, after the guards; one record and a bulk action share this rule."""
    if bool(record["archived"]) != archived:
        record_id = str(record["id"])
        await agg.cache.records.set_record_archived(record_id, archived)
        await record_changes.log_change(agg, record_id, "archive" if archived else "restore")


async def archive_record(
    agg: AggregatorService,
    record_id: str,
    archived: bool,
    *,
    expected_updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Hide a record from default reads (or bring it back); references to it stay valid.

    ``expected_updated_at`` refuses the change with a stale-write 409 if the record changed since.
    """
    await _require_any_record(agg, record_id)
    if archived:
        await guard_record(agg, "archive_record", f"record:{record_id}")
    async with agg.cache.transaction():
        record = await _require_any_record(agg, record_id)
        check_expected(record, expected_updated_at, "record")
        await set_archived(agg, record, archived)
    agg.announce_record_change(str(record["project_id"]), record_id)
    return await _require_any_record(agg, record_id)


async def archive_in_type(
    agg: AggregatorService,
    project_id: str,
    type_name: str,
    record_id: str,
    archived: bool,
    *,
    expected_updated_at: datetime | None = None,
) -> WriteResult:
    """``write_record``'s ``archived``: archive (or restore) one record of this project's type."""
    await require_project(agg, project_id, "write")
    handle = await require_type(agg, project_id, type_name)
    await _require_record(agg, record_id, handle, project_id)
    record = await archive_record(agg, record_id, archived, expected_updated_at=expected_updated_at)
    return WriteResult(record=record, created=False, violations=())


async def referrer_refusal(agg: AggregatorService, record_id: str) -> ConflictError | None:
    """Why ``record_id`` cannot be deleted yet (the records still pointing at it), or None."""
    rows, total = await agg.cache.records.list_referrers(record_id, limit=MAX_DEPENDENTS_SHOWN)
    return await _used_by(agg, rows, total) if total else None


async def delete_record(agg: AggregatorService, record_id: str) -> None:
    """Delete a record nothing points at; otherwise name the records that do."""
    record = await _require_any_record(agg, record_id)
    await guard_record(agg, "delete_record", f"record:{record_id}")
    async with agg.cache.transaction():
        refusal = await referrer_refusal(agg, record_id)
        if refusal is not None:
            raise refusal
        await agg.cache.records.delete_record(record_id)
    agg.announce_record_change(str(record["project_id"]), record_id)


async def _used_by(
    agg: AggregatorService, rows: Sequence[Mapping[str, Any]], total: int
) -> ConflictError:
    """The refusal to delete a referenced record: titles for people, ids in ``details``."""
    names: dict[str, str] = {}
    for row in rows:
        if row["type_id"] not in names:
            found = await agg.cache.records.get_record_type(row["type_id"])
            names[row["type_id"]] = found["name"] if found else "record"
    titles = await record_titles(agg, [str(r["record_id"]) for r in rows])
    referrers = [
        {
            "id": str(r["record_id"]),
            "type": names[r["type_id"]],
            "title": titles[str(r["record_id"])],
            "field": r["field"],
        }
        for r in rows
    ]
    parts = ", ".join(f"{r['type']} {r['title']!r} ({r['field']})" for r in referrers)
    more = f" and {total - len(rows)} more" if total > len(rows) else ""
    return ConflictError(
        f"this record is used by {total} record(s): {parts}{more}; "
        "remove those references first, or archive it instead",
        details={"referrers": referrers, "total": total},
    )


async def link_record(
    agg: AggregatorService, record_id: str, item_id: str, link_type: str, *, remove: bool = False
) -> bool:
    """Link (or unlink) a record and an ordinary note or task; False when unlinking found no
    such link."""
    try:
        kind = LinkType(link_type).value
    except ValueError as exc:
        allowed = ", ".join(t.value for t in LinkType)
        raise RecordValidationError.single(
            "link_type", "invalid_link_type", f"one of {allowed}", link_type
        ) from exc
    await _require_any_record(agg, record_id)
    await require_item(agg, item_id)
    if remove:
        return await agg.cache.records.unlink_record_item(record_id, item_id, kind)
    await agg.cache.records.link_record_item(record_id, item_id, kind)
    return True
