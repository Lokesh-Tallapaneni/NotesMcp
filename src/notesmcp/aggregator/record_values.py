"""A record as a message shows it: its title, type, link and readable field values."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from notesmcp.core.paths import record_page_url
from notesmcp.core.record_model import split_hidden
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef, record_title, reference_ids

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

DELETED_TITLE = "(a deleted record)"


@dataclass(frozen=True, slots=True)
class Related:
    """The types of a batch of records by id, and the titles of the records they point at."""

    definitions: Mapping[str, RecordTypeDef]
    titles: Mapping[str, str]


def blank_record() -> dict[str, Any]:
    """A record with every field a real one has, empty: what an item's event shows."""
    return {"id": "", "title": "", "url": "", "type": "", "type_id": "", "project": "",
            "project_id": None, "archived": False, "fields": {}}  # fmt: skip


async def _definitions(cache: UnifiedCache, type_ids: Iterable[str]) -> dict[str, RecordTypeDef]:
    rows = await cache.records.get_record_types_by_ids(sorted(set(type_ids)))
    return {str(r["id"]): RecordTypeDef.from_json(r["schema"]) for r in rows}


async def read_related(cache: UnifiedCache, rows: Sequence[Mapping[str, Any]]) -> Related:
    """What the event rows ``rows`` need to be shown, each kind read once."""
    definitions = await _definitions(cache, (str(r["type_id"]) for r in rows))
    wanted: set[str] = set()
    for row in rows:
        definition = definitions.get(str(row["type_id"]))
        if definition is None:
            continue
        diff = row["diff"] or {}
        sides = ({k: v[side] for k, v in diff.items()} for side in (0, 1))
        for data in (row["data"] or {}, *sides):
            wanted.update(target for _, _, target in reference_ids(definition, data))
    targets = await cache.records.get_records_by_ids(sorted(wanted))
    missing = {str(t["type_id"]) for t in targets} - set(definitions)
    known = {**definitions, **await _definitions(cache, missing)}
    titles = {
        str(t["id"]): record_title(known.get(str(t["type_id"])), t["data"]) or str(t["id"])
        for t in targets
    }
    return Related(definitions, titles)


def shown_data(
    data: Mapping[str, Any] | None, definition: RecordTypeDef | None
) -> dict[str, Any] | None:
    """A record's values without what a field since removed from the type left behind."""
    if data is None:
        return None
    return split_hidden(definition.fields, data)[0] if definition else {}


def shown_diff(
    diff: Mapping[str, Sequence[Any]] | None, definition: RecordTypeDef | None
) -> dict[str, list[Any]]:
    """A logged change without the fields since removed from the type, in a group too."""
    before, after = (
        shown_data({k: v[side] for k, v in (diff or {}).items()}, definition) or {}
        for side in (0, 1)
    )
    return {k: [before[k], after[k]] for k in before if before[k] != after[k]}


def _shown(field: FieldDef | None, value: Any, titles: Mapping[str, str]) -> Any:
    """One value as a message shows it: money as text, a link as the other record's title,
    a group of fields with each of its own the same way."""
    if field is None or value is None:
        return value
    if isinstance(value, list) and (field.many or field.item is not None):
        return [_shown(field.item or field, v, titles) for v in value]
    if field.kind is FieldKind.OBJECT and isinstance(value, Mapping):
        return {f.name: _shown(f, value.get(f.name), titles) for f in field.fields}
    if field.kind is FieldKind.MONEY and isinstance(value, Mapping):
        return f"{value.get('amount', '')} {value.get('currency', '')}".strip()
    if field.kind is FieldKind.REFERENCE:
        return titles.get(str(value), value)
    return value


def shown_change(
    changes: Mapping[str, Sequence[Any]], definition: RecordTypeDef | None, related: Related
) -> dict[str, list[Any]]:
    return {
        name: [_shown(definition.field(name) if definition else None, v, related.titles)
               for v in pair]
        for name, pair in changes.items()
    }  # fmt: skip


def record_values(
    row: Mapping[str, Any], related: Related, *, project: str, base: str
) -> dict[str, Any]:
    """The ``record`` a template sees; a field without a value reads as empty."""
    definition, data = related.definitions.get(str(row["type_id"])), row["data"]
    record_id, gone = str(row["record_id"]), row["archived"] is None
    fields: dict[str, Any] = {}
    if definition is not None:
        values = split_hidden(definition.fields, data or {})[0]
        fields = {f.name: _shown(f, values.get(f.name), related.titles) for f in definition.fields}
    title = DELETED_TITLE if data is None else record_title(definition, data) or record_id
    return {
        "id": record_id,
        "title": title,
        "url": "" if gone else base + record_page_url(record_id),
        "type": definition.name if definition else "",
        "type_id": str(row["type_id"]),
        "project": project,
        "project_id": str(row["project_id"]),
        "archived": bool(row["archived"]),
        "fields": fields,
    }


__all__ = [
    "Related",
    "blank_record",
    "read_related",
    "record_values",
    "shown_change",
    "shown_data",
    "shown_diff",
]
