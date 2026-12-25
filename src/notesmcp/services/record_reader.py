"""Reading records by id for display: titles, compact references, with each record read once.

Kept apart from ``record_reads`` so the type service can name records without importing the
read module that builds on it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.core.record_model import split_hidden
from notesmcp.core.records import FieldDef, FieldKind, RecordError, RecordTypeDef

# Not a field: named in ``fields``, a compact row carries the version a write checks against.
VERSION_FIELD = "updated_at"
CLIP_CHARS = 200
PREVIEW_ITEMS = 3
RELATED_SHOWN = 10


def is_reference(field: FieldDef | None) -> bool:
    """A reference field, or a list whose items are references."""
    if field is None:
        return False
    if field.kind is FieldKind.REFERENCE:
        return True
    return field.kind is FieldKind.LIST and field.item is not None and is_reference(field.item)


@dataclass(slots=True)
class RecordReader:
    """Per-call lookups so a page of rows fetches each related type and record once."""

    agg: AggregatorService
    definitions: dict[str, RecordTypeDef]
    type_names: dict[str, str]
    records: dict[str, dict[str, Any] | None] = field(default_factory=dict)

    async def prefetch(self, record_ids: Sequence[str]) -> None:
        """Read the records not seen yet in one query, so titles of a page cost no extra reads."""
        missing = sorted({i for i in record_ids if i not in self.records})
        if not missing:
            return
        self.records.update(dict.fromkeys(missing))
        for record in await self.agg.cache.records.get_records_by_ids(missing):
            self.records[str(record["id"])] = record

    async def record(self, record_id: str) -> dict[str, Any] | None:
        await self.prefetch([record_id])
        return self.records[record_id]

    async def prefetch_references(
        self,
        definition: RecordTypeDef,
        stored: Sequence[Mapping[str, Any]],
        names: Sequence[str],
        *,
        expanded: Sequence[str] = (),
    ) -> None:
        """Every record that ``names`` of these records show, read in one query: a reference list
        previews its first PREVIEW_ITEMS (see :meth:`reference`), and an ``expanded`` one (asked
        for with ``include``) lists its first RELATED_SHOWN (see :meth:`related`)."""
        ids: list[str] = []
        for name in dict.fromkeys([*names, *expanded]):
            if not is_reference(definition.field(name)):
                continue
            cap = RELATED_SHOWN if name in expanded else PREVIEW_ITEMS
            for record in stored:
                value = record["data"].get(name)
                shown = value[:cap] if isinstance(value, list) else [value]
                ids.extend(i for i in shown if isinstance(i, str))
        await self.prefetch(ids)

    async def definition(self, type_id: str) -> RecordTypeDef | None:
        if type_id not in self.definitions:
            row = await self.agg.cache.records.get_record_type(type_id)
            if row is None:
                return None
            self.definitions[type_id] = RecordTypeDef.from_json(row["schema"])
            self.type_names[type_id] = row["name"]
        return self.definitions[type_id]

    async def title(self, record: Mapping[str, Any]) -> str:
        """The first summary field of the record that has text, else its id."""
        definition = await self.definition(record["type_id"])
        for name in definition.shown_fields() if definition else ():
            value = record["data"].get(name)
            if isinstance(value, str) and value:
                return value if len(value) <= CLIP_CHARS else value[:CLIP_CHARS]
        return str(record["id"])

    async def title_of(self, record_id: str) -> str:
        record = await self.record(record_id)
        return record_id if record is None else await self.title(record)

    async def reference_label(self, record_id: str) -> str:
        """A referenced record's title, marked when archived so it does not read as live."""
        record = await self.record(record_id)
        if record is None:
            return record_id
        title = await self.title(record)
        return f"{title} (archived)" if record["archived"] else title

    async def reference(self, field: FieldDef, value: Any) -> Any:
        if isinstance(value, list):
            shown = [i for i in value[:PREVIEW_ITEMS] if isinstance(i, str)]
            return {"count": len(value), "preview": [await self.reference_label(i) for i in shown]}
        return await self.reference_label(value) if isinstance(value, str) else value

    async def compact(
        self, definition: RecordTypeDef, record: Mapping[str, Any], names: Sequence[str]
    ) -> dict[str, Any]:
        row: dict[str, Any] = {"id": record["id"]}
        clipped: list[str] = []
        for name in names:
            field, value = definition.field(name), record["data"].get(name)
            if field is None and name == VERSION_FIELD:
                # For a client that writes the row back without overwriting a newer change.
                row[name] = record["updated_at"]
                continue
            if field is None or value is None:
                continue
            value = split_hidden((field,), {name: value})[0][name]
            if is_reference(field):
                row[name] = await self.reference(field, value)
            elif isinstance(value, str) and len(value) > CLIP_CHARS:
                row[name] = value[:CLIP_CHARS] + "…"
                clipped.append(name)
            else:
                row[name] = value
        if clipped:
            row["text_clipped"] = clipped
        return row

    async def related(
        self, definition: RecordTypeDef, record: Mapping[str, Any], include: Sequence[str]
    ) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        expanded: dict[str, list[dict[str, Any]]] = {}
        for name in include:
            if name == "referenced_by":
                extra["referenced_by"] = await self.referenced_by(record["id"])
                continue
            if name == "violations":
                continue
            value = record["data"].get(name)
            ids = value if isinstance(value, list) else [value]
            rows = []
            for target_id in [i for i in ids if isinstance(i, str)][:RELATED_SHOWN]:
                target = await self.record(target_id)
                target_def = await self.definition(target["type_id"]) if target else None
                if target is not None and target_def is not None:
                    row = await self.compact(target_def, target, target_def.shown_fields())
                    if target["archived"]:
                        row["archived"] = True
                    rows.append(row)
            expanded[name] = rows
        if expanded:
            extra["related"] = expanded
        return extra

    async def referenced_by(self, record_id: str) -> list[dict[str, Any]]:
        counts = await self.agg.cache.records.count_referrers_by_field(record_id)
        entries = []
        for group in counts:
            referrers, _ = await self.agg.cache.records.list_referrers(
                record_id,
                limit=PREVIEW_ITEMS,
                include_archived=False,
                type_id=group["type_id"],
                field=group["field"],
            )
            await self.prefetch([str(row["record_id"]) for row in referrers])
            titles = [await self.title_of(row["record_id"]) for row in referrers]
            await self.definition(group["type_id"])
            entries.append(
                {
                    "type": self.type_names.get(group["type_id"], group["type_id"]),
                    "field": group["field"],
                    "count": group["count"],
                    "preview": titles,
                }
            )
        return entries


async def record_titles(agg: AggregatorService, record_ids: Sequence[str]) -> dict[str, str]:
    """Each record's title (its first summary field with text, else its id), read in one query."""
    reader = RecordReader(agg, {}, {})
    await reader.prefetch(record_ids)
    return {i: await reader.title_of(i) for i in record_ids}


__all__ = [
    "VERSION_FIELD",
    "RecordReader",
    "is_reference",
    "record_titles",
]


async def reference_errors(
    agg: AggregatorService, project_id: str, refs: Sequence[tuple[FieldDef, str, str]]
) -> list[RecordError]:
    """Each reference (field, path, id) whose record is gone or of another type."""
    errors: list[RecordError] = []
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
    for ref, path, target_id in refs:
        target = targets.get(target_id)
        target_type = types.get(str(target["type_id"])) if target else None
        # A record of an archived type is not of the live type that now has its name.
        name = target_type["name"] if target_type else ""
        if target_type and target_type["archived"]:
            name = f"{name} (archived type)"
        if target is None or target["project_id"] != project_id:
            errors.append(RecordError(path, "reference_not_found", "an existing record", target_id))
            continue
        declared = ref.item.target_type if ref.kind is FieldKind.LIST and ref.item else None
        declared = declared or ref.target_type
        if declared is not None and name.lower() != declared.lower():
            errors.append(RecordError(path, "reference_wrong_type", declared, name))
    return errors
