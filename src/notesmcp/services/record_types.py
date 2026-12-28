"""Record types: define, edit, archive and describe the shapes a project's records follow."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal, NoReturn, NotRequired, Protocol, TypedDict

from pydantic import BaseModel

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import guard
from notesmcp.core import limits
from notesmcp.core.errors import (
    ConfirmRequiredError,
    ConflictError,
    NotFoundError,
    RecordValidationError,
    StaleWriteError,
    ValidationError,
)
from notesmcp.core.record_model import (
    compile_record_model,
    hidden_paths,
    split_hidden,
    validate_record,
    with_defaults,
    with_hidden,
    without_hidden,
)
from notesmcp.core.records import (
    MISSING,
    FieldDef,
    FieldKind,
    RecordError,
    RecordTypeDef,
    check_schema,
    filter_operators,
    is_sortable,
    normalize_key,
    reference_ids,
)
from notesmcp.security import scope
from notesmcp.services._shared import require_project
from notesmcp.services.record_reader import record_titles, reference_errors

RemovedValues = Literal["keep", "delete"]
MAX_TYPE_NAME_CHARS = limits.MAX_RECORD_TYPE_NAME_CHARS
_PAGE = 500
# An edit whose type or records change while it is worked out is worked out again, this often.
_EDIT_TRIES = 3
_TIGHTEN_UP = ("minimum", "min_length", "min_items")
_TIGHTEN_DOWN = ("maximum", "max_length", "max_items")

# A (type id, version) pair names one immutable definition, so a shared cache cannot go stale.
MAX_CACHED_MODELS = 256
_MODELS: dict[tuple[str, int], type[BaseModel]] = {}


def remember_model(key: tuple[str, int], model: type[BaseModel]) -> None:
    """Keep a compiled model, dropping the oldest ones past the cap."""
    while len(_MODELS) >= MAX_CACHED_MODELS:
        _MODELS.pop(next(iter(_MODELS)))
    _MODELS[key] = model


class RecordTypeRow(TypedDict):
    """A stored record type as archive and restore answer it."""

    id: str
    project_id: str
    name: str
    purpose: str
    schema: dict[str, Any]
    summary_fields: list[str]
    key_fields: list[str]
    mode: str
    version: int
    archived: bool
    created_by: str
    created_at: str
    updated_at: str


@dataclass(slots=True, frozen=True)
class TypeHandle:
    """A stored type with its parsed definition and its compiled validator."""

    row: dict[str, Any]
    definition: RecordTypeDef
    model: type[BaseModel]


def _handle(row: dict[str, Any]) -> TypeHandle:
    definition = RecordTypeDef.from_json(row["schema"])
    key = (row["id"], int(row["version"]))
    model = _MODELS.get(key)
    if model is None:
        model = compile_record_model(definition)
        remember_model(key, model)
    return TypeHandle(row=row, definition=definition, model=model)


def _references(fields: tuple[FieldDef, ...], prefix: str = "") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for field in fields:
        path = f"{prefix}.{field.name}" if prefix else field.name
        if field.kind is FieldKind.REFERENCE and field.target_type:
            found.append((path, field.target_type))
        if field.item is not None:
            found.extend(_references((field.item,), path))
        found.extend(_references(field.fields, path))
    return found


async def _schema_problems(
    agg: AggregatorService,
    project_id: str,
    type_def: RecordTypeDef,
    keep: frozenset[str] = frozenset(),
) -> list[RecordError]:
    problems = check_schema(type_def)
    name = type_def.name.strip()
    if not name or len(name) > MAX_TYPE_NAME_CHARS:
        problems.append(
            RecordError("name", "invalid_name", f"1 to {MAX_TYPE_NAME_CHARS} characters", name)
        )
    rows = await agg.cache.records.list_record_types(project_id, include_archived=True)
    # An archived type stays a valid target only for references the type already had.
    existing = {
        t["name"].lower(): t["name"] for t in rows if not t["archived"] or t["name"].lower() in keep
    }
    existing[name.lower()] = name
    for path, target in _references(type_def.fields):
        if target.lower() not in existing:
            options = tuple(sorted(existing.values()))
            problems.append(
                RecordError(path, "unknown_target_type", "an existing type", target, options)
            )
    return problems


def _raise_if(problems: list[RecordError]) -> None:
    if problems:
        raise RecordValidationError([p.as_dict() for p in problems])


def _diff_field(old: FieldDef, new: FieldDef, path: str) -> list[tuple[bool, str]]:
    changes: list[tuple[bool, str]] = []
    if old.kind is not new.kind:
        return [(True, f"Changed {path} from {old.kind.value} to {new.kind.value}")]
    if new.required and not old.required and new.default is MISSING:
        changes.append((True, f"Made {path} required"))
    if old.required and not new.required:
        changes.append((False, f"Made {path} optional"))
    if (old.many, old.target_type) != (new.many, new.target_type):
        changes.append((True, f"Changed what {path} points to"))
    removed = [o for o in old.options if o not in new.options]
    if removed:
        changes.append((True, f"Removed option {', '.join(removed)} from {path}"))
    added = [o for o in new.options if o not in old.options]
    if added:
        changes.append((False, f"Added option {', '.join(added)} to {path}"))
    for attribute in (*_TIGHTEN_UP, *_TIGHTEN_DOWN):
        before, after = getattr(old, attribute), getattr(new, attribute)
        if before == after:
            continue
        up = attribute in _TIGHTEN_UP
        tighter = after is not None and (
            before is None or (after > before if up else after < before)
        )
        changes.append((tighter, f"{'Tightened' if tighter else 'Loosened'} {attribute} on {path}"))
    if new.currency is not None and new.currency != old.currency:
        # Fixing a currency, or changing it, leaves records in another currency outside it.
        changes.append((True, f"Set the currency of {path} to {new.currency}"))
    if old.currency is not None and new.currency is None:
        changes.append((False, f"Let {path} hold any currency"))
    if old.precision != new.precision:
        changes.append((False, f"Changed how many decimals {path} shows"))
    if new.pattern is not None and new.pattern != old.pattern:
        changes.append((True, f"Changed the pattern on {path}"))
    if old.pattern is not None and new.pattern is None:
        changes.append((False, f"Removed the pattern on {path}"))
    if old.item is not None and new.item is not None:
        changes.extend(_diff_field(old.item, new.item, f"{path}[]"))
    changes.extend(_diff_fields(old.fields, new.fields, path))
    return changes


def _diff_fields(
    old: tuple[FieldDef, ...], new: tuple[FieldDef, ...], prefix: str = ""
) -> list[tuple[bool, str]]:
    changes: list[tuple[bool, str]] = []
    old_by, new_by = {f.name: f for f in old}, {f.name: f for f in new}
    for name, field in old_by.items():
        path = f"{prefix}.{name}" if prefix else name
        if name not in new_by:
            # Not breaking: the values left behind are hidden or deleted, and never checked.
            changes.append((False, f"Removed field {path}"))
        else:
            changes.extend(_diff_field(field, new_by[name], path))
    for name, field in new_by.items():
        if name not in old_by:
            path = f"{prefix}.{name}" if prefix else name
            breaking = field.required and field.default is MISSING
            kind = "required field" if breaking else "field"
            changes.append((breaking, f"Added {kind} {path}"))
    return changes


def _diff(old: RecordTypeDef, new: RecordTypeDef) -> list[tuple[bool, str]]:
    changes = _diff_fields(old.fields, new.fields)
    if old.key_fields != new.key_fields:
        changes.append((True, "Changed the unique key"))
    if old.summary_fields != new.summary_fields:
        changes.append((False, "Changed the summary fields"))
    if old.mode != new.mode:
        changes.append((False, f"Switched to {new.mode} mode"))
    return changes


def breaking_changes(
    old: RecordTypeDef, new: RecordTypeDef, *, changes: list[tuple[bool, str]] | None = None
) -> list[str]:
    """Sentences for each change that existing records may not satisfy; ``changes`` is the diff
    when the caller has it already (comparing a long enum's options twice is not free)."""
    found = _diff(old, new) if changes is None else changes
    return [sentence for breaking, sentence in found if breaking]


async def _pages_of(agg: AggregatorService, type_id: str) -> AsyncIterator[list[dict[str, Any]]]:
    """A type's records a page at a time, archived ones included, by keyset (no count)."""
    after: tuple[str, str] | None = None
    while True:
        page = await agg.cache.records.page_type_records(type_id, limit=_PAGE, after=after)
        if page:
            yield page
        if len(page) < _PAGE:
            return
        after = (str(page[-1]["created_at"]), str(page[-1]["id"]))


def _check_renames(old: RecordTypeDef, new: RecordTypeDef, renames: Mapping[str, str]) -> None:
    """Each rename goes from a field the type has to one it will have, never onto another's
    values."""
    old_names, new_names = {f.name for f in old.fields}, {f.name for f in new.fields}
    targets = list(renames.values())
    for before, after in renames.items():
        if before not in old_names:
            reason = f"{before} is not a field of this type"
        elif after not in new_names:
            reason = f"{after} is not a field of the new definition"
        elif after in old_names and after not in renames:
            reason = f"{after} already has values of its own"
        elif targets.count(after) > 1:
            reason = f"two fields cannot both become {after}"
        else:
            continue
        raise ValidationError(field="renames", reason=reason)


def _renamed(type_def: RecordTypeDef, renames: Mapping[str, str]) -> RecordTypeDef:
    """``type_def`` with its top-level fields under their new names."""
    return replace(
        type_def,
        fields=tuple(replace(f, name=renames.get(f.name, f.name)) for f in type_def.fields),
        summary_fields=tuple(renames.get(n, n) for n in type_def.summary_fields),
        key_fields=tuple(renames.get(n, n) for n in type_def.key_fields),
    )


def _rename_values(data: Mapping[str, Any], renames: Mapping[str, str]) -> dict[str, Any]:
    out = {name: value for name, value in data.items() if name not in renames}
    out.update({after: data[before] for before, after in renames.items() if before in data})
    return out


async def _refuse_key_clash(agg: AggregatorService, record_ids: list[str]) -> NoReturn:

    titles = await record_titles(agg, record_ids)
    first, second = (titles[i] for i in record_ids)
    raise ConflictError(
        f"the new key would give {first!r} and {second!r} the same key; "
        "change or remove one of them first",
        details={"record_ids": record_ids},
    )


@dataclass(slots=True)
class _Checked:
    """What reading a type's records under a new definition found, kept without the rows."""

    filled: dict[str, str]
    # Records in which a renamed field held a value.
    moved: list[str]
    broken: dict[str, list[dict[str, Any]]]
    keys: dict[str, str | None] | None
    # The records holding a value in each field this edit removes.
    removed: dict[str, list[str]]
    refs: list[tuple[str, str, str]]
    # The references a returning field brings back, as (field, path, target).
    returned: list[tuple[FieldDef, str, str]]


async def _check_records(
    agg: AggregatorService,
    type_id: str,
    old: RecordTypeDef,
    type_def: RecordTypeDef,
    *,
    renames: Mapping[str, str],
    removed_values: RemovedValues | None,
    rekey: bool,
) -> _Checked:
    """Every record under ``type_def``, a page at a time: its data after the renames, removals and
    new defaults, what each breaks and (``rekey``) its new key, two records never sharing one.
    ``old`` is the definition before, already under the new names."""
    model = compile_record_model(type_def)
    checked = _Checked(
        filled={},
        moved=[],
        broken={},
        keys={} if rekey else None,
        removed={},
        refs=[],
        returned=[],
    )
    known = {f.name for f in old.fields}
    # A renamed field may only take a name of another that moves too, or one no record uses.
    taken: Counter[str] = Counter()
    owner: dict[str, str] = {}
    async for page in _pages_of(agg, type_id):
        for record in page:
            rid = str(record["id"])
            taken.update(
                name
                for name in renames.values()
                if name not in renames and record["data"].get(name) is not None
            )
            stored = _rename_values(record["data"], renames)
            # Also when two equal values swap: each now belongs to the other field.
            if any(a != b and a in record["data"] for a, b in renames.items()):
                checked.moved.append(rid)
            _, removed = split_hidden(type_def.fields, split_hidden(old.fields, stored)[0])
            for path in hidden_paths(type_def.fields, removed):
                checked.removed.setdefault(path, []).append(rid)
            if removed_values == "delete":
                stored = without_hidden(type_def.fields, stored, removed)
            shown, hidden = split_hidden(type_def.fields, stored)
            # A field added with a default is given to the records already stored, so reads and
            # filters see it as they would on a record written now.
            data = with_defaults(type_def.fields, shown)
            whole = with_hidden(type_def.fields, data, hidden)
            if whole != record["data"]:
                checked.filled[rid] = json.dumps(whole)
            found = reference_ids(type_def, data)
            checked.refs.extend((rid, f.name, to) for f, _, to in found)
            checked.returned.extend(ref for ref in found if ref[0].name not in known)
            errors = validate_record(type_def, data, model=model).errors
            if errors:
                checked.broken[rid] = [e.as_dict() for e in errors]
            if checked.keys is not None:
                key = normalize_key(type_def, data)
                if key is not None and key in owner:
                    await _refuse_key_clash(agg, [owner[key], rid])
                if key is not None:
                    owner[key] = rid
                checked.keys[rid] = key
    for name, count in taken.items():
        raise ValidationError(
            field="renames",
            reason=f"{count} record(s) keep values of a removed field named {name}; use another "
            "name, or add that field back and remove it with its values first",
        )
    return checked


def _removal_id(removed: Mapping[str, list[str]]) -> str:
    """Names the values an edit removes, to tell whether they are still the ones reviewed."""
    held = sorted((field, sorted(ids)) for field, ids in removed.items())
    return hashlib.sha256(json.dumps(held).encode()).hexdigest()[:16]


async def _refuse_lost_references(
    agg: AggregatorService, project_id: str, refs: list[tuple[FieldDef, str, str]]
) -> None:
    """A field cannot return with references no write would accept: its records could not be
    saved again."""
    errors = await reference_errors(agg, project_id, refs) if refs else []
    if errors:
        names = ", ".join(sorted({e.path.split("[")[0] for e in errors}))
        raise ConflictError(
            f"{len(errors)} value(s) kept from when {names} was removed point at a record that is "
            "gone or of another type; add the field as text first to correct or clear them"
        )


async def define_type(
    agg: AggregatorService, project_id: str, type_def: RecordTypeDef, *, author: str
) -> dict[str, Any]:
    """Validate and store a new record type; raises with every problem found."""
    await require_project(agg, project_id, "write")
    _raise_if(await _schema_problems(agg, project_id, type_def))
    compile_record_model(type_def)
    async with agg.cache.transaction():
        # Counted inside the transaction so two concurrent defines cannot both pass the limit.
        _check_type_limit(await agg.cache.records.list_record_types(project_id))
        created = await agg.cache.records.create_record_type(
            project_id=project_id,
            name=type_def.name.strip(),
            purpose=type_def.purpose,
            schema_json=json.dumps(type_def.to_json()),
            summary_fields=list(type_def.summary_fields),
            key_fields=list(type_def.key_fields),
            mode=type_def.mode,
            author=author,
        )
    agg.announce_record_change(project_id)
    return created


def _check_type_limit(active: list[Any]) -> None:
    limit = limits.MAX_RECORD_TYPES_PER_PROJECT
    if len(active) >= limit:
        raise ConflictError(f"a project holds at most {limit} record types")


async def _require_row(
    agg: AggregatorService, type_id: str, *, archived_too: bool = False
) -> dict[str, Any]:
    missing = f"record type not found: {type_id}"
    row = await agg.cache.records.get_record_type(type_id)
    if row is None or (row["archived"] and not archived_too):
        raise NotFoundError(missing)
    scope.require_project(row["project_id"], "write", missing=missing)
    return row


async def edit_type(
    agg: AggregatorService,
    type_id: str,
    type_def: RecordTypeDef,
    *,
    author: str,
    confirm_breaking: bool = False,
    renames: Mapping[str, str] | None = None,
    removed_values: RemovedValues | None = None,
    reviewed_removal: str | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Replace a type's definition. A breaking edit that affects records needs confirmation.

    ``renames`` (old name to new) moves the stored values along; without it a new name is a new
    field. Removing a field that holds values needs ``removed_values``: "keep" hides them until a
    field of that name returns, "delete" drops them. ``reviewed_removal``, from the refusal that
    asked, asks again when other records hold such values by now. ``expected_version`` refuses an
    edit made from an older version of the type.

    Every record is read and checked outside the write block, so other writes never wait on
    it; the block then writes only if neither the type nor its records changed meanwhile, and
    otherwise the edit is worked out again.
    """
    for _ in range(_EDIT_TRIES):
        plan = await _plan_edit(
            agg,
            type_id,
            type_def,
            confirm_breaking=confirm_breaking,
            renames=renames or {},
            removed_values=removed_values,
            reviewed_removal=reviewed_removal,
            expected_version=expected_version,
        )
        events = history = None
        erases = False
        if renames or removed_values == "delete":
            # An edit in between changes the stamp too, so the definition read here is the plan's.
            row = await _require_row(agg, type_id)
            old = _renamed(RecordTypeDef.from_json(row["schema"]), renames or {})
            # The choice alone erases nothing: an edit that removes no field leaves what waits.
            erases = removed_values == "delete" and _removes_a_field(old.fields, type_def.fields)
            store, args = agg.cache.records, (type_id, old, type_def, renames or {})
            events = _LoggedValues(store.list_event_values_of_type, *args, delete=erases)
            history = _LoggedValues(store.list_history_values_of_type, *args, delete=erases)
            await events.read()
            await history.read()
        async with agg.cache.transaction():
            if await agg.cache.records.get_type_edit_stamp(type_id) != plan.stamp:
                continue
            # The stamp covers this type's records only; a target may have been deleted since.
            await _refuse_lost_references(agg, plan.project_id, plan.returned)
            updated = await _apply_edit(agg, type_id, type_def, plan, author)
            if events is not None and history is not None:
                await events.read()  # what was logged since
                await history.read()
                await agg.cache.records.update_event_values(events.changed)
                await agg.cache.records.update_history_values(history.changed)
            if erases:
                await agg.cache.records.erase_type_deliveries(type_id)
        agg.announce_record_change(plan.project_id)
        return updated
    raise ConflictError("the type or its records kept changing while it was edited; try again")


def _removes_a_field(old: tuple[FieldDef, ...], new: tuple[FieldDef, ...]) -> bool:
    """Whether a field of ``old``, or one in its groups, is not in ``new``."""
    left = {f.name: f for f in new}
    return any(
        f.name not in left
        or (
            f.kind is left[f.name].kind is FieldKind.OBJECT
            and _removes_a_field(f.fields, left[f.name].fields)
        )
        for f in old
    )


class _ReadLog(Protocol):
    async def __call__(
        self, type_id: str, *, after_id: int, limit: int
    ) -> list[dict[str, Any]]: ...


class _LoggedValues:
    """The same edit made to the values in a log ``read_page`` reads: the records' History, or the
    event log an automation or a webhook may still have to read. They move to their field's new
    name, so that deleting the field later finds them, and with ``delete`` those of the removed
    fields go. ``old`` is under the new names.

    ``read`` works out the rows added since the last call. The log can be long, so the first call
    is made before the write block, which then has only the newest rows left to read. A value an
    earlier removal kept gives way to a renamed field that takes its name: the row describes a
    past change or a deleted record, and is read under the type's present fields.
    """

    def __init__(
        self,
        read_page: _ReadLog,
        type_id: str,
        old: RecordTypeDef,
        type_def: RecordTypeDef,
        renames: Mapping[str, str],
        *,
        delete: bool,
    ) -> None:
        self._read_page, self._type_id = read_page, type_id
        self._old, self._new = old, type_def
        self._renames, self._delete = renames, delete
        self._after = 0
        self.changed: list[dict[str, Any]] = []

    async def read(self) -> None:
        while page := await self._read_page(self._type_id, after_id=self._after, limit=_PAGE):
            self._after = int(page[-1]["id"])
            for row in page:
                diff = row["diff"]
                if diff is not None:
                    was, now = (
                        self._left({k: v[side] for k, v in diff.items()}) for side in (0, 1)
                    )
                    names = {**was, **now}
                    diff = {k: [was.get(k), now.get(k)] for k in names if was.get(k) != now.get(k)}
                data = None if row["data"] is None else self._left(row["data"])
                if (diff, data) != (row["diff"], row["data"]):
                    self.changed.append({"id": row["id"], "diff": diff, "data": data})

    def _left(self, data: Mapping[str, Any]) -> dict[str, Any]:
        stored = _rename_values(data, self._renames)
        if not self._delete:
            return stored
        _, removed = split_hidden(self._new.fields, split_hidden(self._old.fields, stored)[0])
        return without_hidden(self._new.fields, stored, removed)


@dataclass(frozen=True, slots=True)
class _EditPlan:
    """An edit worked out from one read of the type and its records."""

    stamp: tuple[int, int, str | None]
    project_id: str
    summary: str
    filled: dict[str, str]
    moved: list[str]
    rekey: dict[str, str | None] | None
    # None: no rule changed, so the stored violations still hold and move to the new version.
    broken: dict[str, list[dict[str, Any]]] | None
    # None: the type's reference fields stayed as they were.
    refs: list[tuple[str, str, str]] | None
    returned: list[tuple[FieldDef, str, str]]


def _reference_paths(type_def: RecordTypeDef) -> set[str]:
    return {path for path, _ in _references(type_def.fields)}


async def _plan_edit(
    agg: AggregatorService,
    type_id: str,
    type_def: RecordTypeDef,
    *,
    confirm_breaking: bool,
    renames: Mapping[str, str],
    removed_values: RemovedValues | None,
    reviewed_removal: str | None,
    expected_version: int | None,
) -> _EditPlan:
    # The stamp first: a write after it, even during the reads below, makes the edit stale.
    stamp = await agg.cache.records.get_type_edit_stamp(type_id)
    row = await _require_row(agg, type_id)
    if expected_version is not None and int(row["version"]) != expected_version:
        raise StaleWriteError(
            resource_id=type_id, current_updated_at=row["updated_at"], kind="record_type"
        )
    if type_def.name != row["name"]:
        _raise_if([RecordError("name", "immutable_name", row["name"], type_def.name)])
    before = RecordTypeDef.from_json(row["schema"])
    _check_renames(before, type_def, renames)
    old = _renamed(before, renames)
    keep = frozenset(target.lower() for _, target in _references(old.fields))
    _raise_if(await _schema_problems(agg, row["project_id"], type_def, keep))
    compile_record_model(type_def)
    changes = _diff(old, type_def)
    breaking = breaking_changes(old, type_def, changes=changes)
    rekey = old.key_fields != type_def.key_fields
    moved = [f"Renamed field {a} to {b}" for a, b in renames.items() if a != b]
    summary = "; ".join([*moved, *(sentence for _, sentence in changes)]) or "No changes"
    if not moved and old.fields == type_def.fields and not rekey and old.mode == type_def.mode:
        # A purpose or summary edit changes no record's data, key or validity: nothing to read.
        return _EditPlan(stamp, str(row["project_id"]), summary, {}, [], None, None, None, [])
    checked = await _check_records(
        agg,
        type_id,
        old,
        type_def,
        renames=renames,
        removed_values=removed_values,
        rekey=rekey,
    )
    await _refuse_lost_references(agg, str(row["project_id"]), checked.returned)
    reviewed = removed_values is not None and (
        removed_values == "keep"
        or reviewed_removal is None
        or reviewed_removal == _removal_id(checked.removed)
    )
    removed = {} if reviewed else checked.removed
    _check_edit_allowed(old, type_def, breaking, len(checked.broken), confirm_breaking, removed)
    return _EditPlan(
        stamp=stamp,
        project_id=str(row["project_id"]),
        summary=summary,
        filled=checked.filled,
        moved=checked.moved,
        rekey=checked.keys,
        broken=checked.broken,
        refs=(
            checked.refs
            if moved or _reference_paths(before) != _reference_paths(type_def)
            else None
        ),
        returned=checked.returned,
    )


async def _apply_edit(
    agg: AggregatorService, type_id: str, type_def: RecordTypeDef, plan: _EditPlan, author: str
) -> dict[str, Any]:
    updated = await agg.cache.records.update_record_type(
        type_id,
        schema_json=json.dumps(type_def.to_json()),
        summary_fields=list(type_def.summary_fields),
        key_fields=list(type_def.key_fields),
        mode=type_def.mode,
        summary=plan.summary,
        author=author,
    )
    if plan.filled or plan.moved:
        await agg.cache.records.update_record_data(plan.filled, plan.moved)
    if plan.rekey is not None:
        await agg.cache.records.rekey_records(type_id, plan.rekey)
    if plan.refs is not None:
        await agg.cache.records.replace_type_refs(type_id, plan.refs)
    version = int(updated["version"])
    if plan.broken is None:
        await agg.cache.records.restamp_type_violations(type_id, version)
    else:
        await agg.cache.records.replace_type_violations(type_id, version, plan.broken)
    await agg.cache.records.stamp_validated_version(type_id, version)
    return updated


def _check_edit_allowed(
    old: RecordTypeDef,
    new: RecordTypeDef,
    breaking: list[str],
    affected: int,
    confirmed: bool,
    removed: Mapping[str, list[str]],
) -> None:
    """Refuse an edit that would break records unless it is confirmed or the type only reports,
    and one that removes fields holding values (``removed``: field to record ids) with no choice."""
    listed = "; ".join(breaking)
    if affected and breaking and new.mode == "enforce":
        raise ConflictError(
            f"this edit would break {affected} record(s) ({listed}); "
            "switch the type to report mode first, then edit"
        )
    breaks = affected if breaking and not confirmed else 0
    if breaks or removed:
        parts = [f"this edit would break {breaks} record(s) ({listed}); confirm to apply it"]
        held = ", ".join(f"{field} ({len(ids)} record(s))" for field, ids in removed.items())
        values = (
            f"removed fields hold values: {held}; send removed_values keep (hidden), or delete "
            "with the reviewed_removal given here"
        )
        raise ConfirmRequiredError(
            "; ".join((parts if breaks else []) + ([values] if removed else [])),
            details={
                "affected": breaks,
                "removed": [{"field": f, "records": len(ids)} for f, ids in removed.items()],
                "reviewed_removal": _removal_id(removed) if removed else None,
            },
        )
    # Also when nothing in the edit is breaking: a returning field brings its kept values back.
    if affected and new.mode == "enforce":
        raise ConflictError(
            f"{affected} record(s) break this type; fix them first, or use report mode"
        )


async def set_mode(
    agg: AggregatorService, type_id: str, mode: str, *, author: str
) -> dict[str, Any]:
    """Switch a type between report and enforce; enforce is refused while records break it."""
    if mode == "report":
        chosen: Literal["report", "enforce"] = "report"
    elif mode == "enforce":
        chosen = "enforce"
    else:
        raise RecordValidationError.single("mode", "invalid_mode", "report or enforce", mode)
    row = await _require_row(agg, type_id)
    current = RecordTypeDef.from_json(row["schema"])
    return await edit_type(agg, type_id, replace(current, mode=chosen), author=author)


async def archive_type(agg: AggregatorService, type_id: str) -> RecordTypeRow:
    """Hide a type and its records from default reads; answers the archived type.

    Refused while another type has a reference field pointing at it: those references would
    then resolve to nothing, or to a new type that takes the name.
    """
    target = await _require_row(agg, type_id)
    await guard(
        agg.cache,
        "archive_record_type",
        item_id=f"record_type:{type_id}",
        synced=False,
        is_note=False,
    )
    pointing = [
        {"type": other["name"], "field": path}
        for other in await agg.cache.records.list_record_types(target["project_id"])
        if other["id"] != type_id
        for path, name in _references(RecordTypeDef.from_json(other["schema"]).fields)
        if name.lower() == target["name"].lower()
    ]
    if pointing:
        where = ", ".join(f"{p['type']}.{p['field']}" for p in pointing)
        raise ConflictError(
            f"{where} point{'s' if len(pointing) == 1 else ''} at {target['name']}; "
            "change or remove those fields first, then archive it",
            details={"referrers": pointing},
        )
    await agg.cache.records.set_record_type_archived(type_id, True)
    agg.announce_record_change(str(target["project_id"]))
    return await _stored_row(agg, type_id)


async def restore_type(agg: AggregatorService, type_id: str) -> RecordTypeRow:
    """Bring an archived type and its records back; answers the type.

    Refused while an active type has taken its name, or the project already holds its limit.
    """
    target = await _require_row(agg, type_id, archived_too=True)
    if not target["archived"]:
        return _typed_row(target)
    async with agg.cache.transaction():
        active = await agg.cache.records.list_record_types(target["project_id"])
        if any(t["name"].lower() == target["name"].lower() for t in active):
            raise ConflictError(
                f"another type is named {target['name']}; rename or archive it first",
                details={"name": target["name"]},
            )
        _check_type_limit(active)
        await agg.cache.records.set_record_type_archived(type_id, False)
    agg.announce_record_change(str(target["project_id"]))
    return await _stored_row(agg, type_id)


async def _stored_row(agg: AggregatorService, type_id: str) -> RecordTypeRow:
    row = await agg.cache.records.get_record_type(type_id)
    if row is None:
        raise NotFoundError(f"record type not found: {type_id}")
    return _typed_row(row)


def _typed_row(row: dict[str, Any]) -> RecordTypeRow:
    return RecordTypeRow(
        id=row["id"],
        project_id=row["project_id"],
        name=row["name"],
        purpose=row["purpose"],
        schema=row["schema"],
        summary_fields=row["summary_fields"],
        key_fields=row["key_fields"],
        mode=row["mode"],
        version=row["version"],
        archived=row["archived"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


async def require_type(agg: AggregatorService, project_id: str, type_name: str) -> TypeHandle:
    """The active type with this name (case-insensitive), or ``NotFoundError``.

    An unknown project is named as such, not as a missing type, on every route that takes one.
    """
    row = await agg.cache.records.find_record_type(project_id, type_name)
    if row is None:
        await require_project(agg, project_id)
        raise NotFoundError(f"record type not found: {type_name}")
    return _handle(row)


class TypeSummary(TypedDict):
    """A record type in the short form a project's list shows."""

    name: str
    purpose: str
    records: int
    points_to: list[str]
    violations: NotRequired[int]


class TypeSummaries(TypedDict):
    types: list[TypeSummary]


class TypeDetail(TypedDict):
    """One record type in full: what a client reads before writing a record."""

    id: str
    name: str
    purpose: str
    version: int
    mode: str
    key_fields: list[str]
    summary_fields: list[str]
    shown_fields: list[str]
    fields: list[dict[str, Any]]
    filterable: dict[str, list[str]]
    sortable: list[str]
    records: int
    violations: NotRequired[int]


async def describe_types(agg: AggregatorService, project_id: str) -> TypeSummaries:
    """The project's record types, each briefly: purpose, record count, types it points to."""
    await require_project(agg, project_id)
    rows = await agg.cache.records.list_record_types(project_id)
    return {"types": await summarize_types(agg, project_id, rows)}


async def summarize_types(
    agg: AggregatorService, project_id: str, rows: list[dict[str, Any]]
) -> list[TypeSummary]:
    """:func:`describe_types` of type rows already read, in their order."""
    counts = await agg.cache.records.count_records(project_id)
    broken = await agg.cache.records.count_violations(project_id)
    return summaries_of(rows, counts, broken)


def summaries_of(
    rows: list[dict[str, Any]], counts: Mapping[str, int], broken: Mapping[str, int]
) -> list[TypeSummary]:
    """One project's type rows as summaries, with record and violation counts by type id."""
    names = {r["name"].lower(): r["name"] for r in rows}
    types: list[TypeSummary] = []
    for row in rows:
        definition = RecordTypeDef.from_json(row["schema"])
        targets = {names.get(t.lower(), t) for _, t in _references(definition.fields)}
        entry: TypeSummary = {
            "name": row["name"],
            "purpose": row["purpose"],
            "records": counts.get(row["id"], 0),
            "points_to": sorted(targets),
        }
        if broken.get(row["id"]):
            entry["violations"] = broken[row["id"]]
        types.append(entry)
    return types


async def describe_type(agg: AggregatorService, project_id: str, type_name: str) -> TypeDetail:
    """One record type's full definition, by name."""
    await require_project(agg, project_id)
    handle = await require_type(agg, project_id, type_name)
    row, definition = handle.row, handle.definition
    described: TypeDetail = {
        "id": row["id"],
        "name": row["name"],
        "purpose": row["purpose"],
        "version": row["version"],
        "mode": row["mode"],
        "key_fields": list(definition.key_fields),
        "summary_fields": list(definition.summary_fields),
        "shown_fields": list(definition.shown_fields()),
        "fields": definition.to_json()["fields"],
        "filterable": {
            f.name: list(ops) for f in definition.fields if (ops := filter_operators(f))
        },
        "sortable": [f.name for f in definition.fields if is_sortable(f)],
        "records": (await agg.cache.records.count_records(project_id)).get(row["id"], 0),
    }
    violations = (await agg.cache.records.count_violations(project_id)).get(row["id"])
    if violations:
        described["violations"] = violations
    return described
