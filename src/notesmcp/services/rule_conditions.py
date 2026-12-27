"""Joined conditions as automations and webhooks save them, and the catalog of what a rule can
check: the fields, their operators and choices, and each record type's own fields."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.automation_events import TRIGGERS
from notesmcp.core.conditions import Conditions, checked_conditions, record_type_ids
from notesmcp.core.errors import ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.rule_fields import (
    MANY_VALUES,
    OPERATORS,
    RECORD_FIELD_PREFIX,
    RULE_FIELDS,
    kind_of,
    member_of,
)
from notesmcp.services._shared import project_path


class RuleCatalog(TypedDict):
    fields: list[dict[str, Any]]
    operators: dict[str, list[str]]
    record_types: list[dict[str, Any]]


def _choices(agg: AggregatorService) -> dict[str, list[str]]:
    """The values only this server knows, by rule field."""
    return {"event.name": [t.name for t in TRIGGERS], "item.source": sorted(agg.sources)}


async def checked(
    agg: AggregatorService, raw: Any, *, events: Sequence[str], expression: bool
) -> Conditions:
    """``raw`` conditions as stored, every project, record type and record they name existing (a
    ValidationError names the rule that is wrong by its path)."""
    named = record_type_ids(raw) if isinstance(raw, Mapping) else []
    rows = await agg.cache.records.get_record_types_by_ids(named)
    types = {str(r["id"]): RecordTypeDef.from_json(r["schema"]) for r in rows}
    out = checked_conditions(
        raw, events=events, types=types, choices=_choices(agg), expression=expression
    )
    for g, group in enumerate(out.get("groups", ())):
        for r, rule in enumerate(group["rules"]):
            path = f"conditions.groups[{g}].rules[{r}].value"
            await _require_named(agg, rule, path, types)
    return out


async def _require_named(
    agg: AggregatorService, rule: Mapping[str, Any], path: str, types: Mapping[str, RecordTypeDef]
) -> None:
    if "value" not in rule:
        return
    values = rule["value"] if rule["op"] in MANY_VALUES else [rule["value"]]
    if rule["field"].startswith(RECORD_FIELD_PREFIX):
        name = rule["field"].removeprefix(RECORD_FIELD_PREFIX)
        definition = types[rule["record_type"]].field(name)
        if definition is None or member_of(definition).kind is not FieldKind.REFERENCE:
            return
        found = {str(r["id"]) for r in await agg.cache.records.get_records_by_ids(values)}
        what = "record"
    elif (kind := RULE_FIELDS[rule["field"]].kind) == "project":
        found = {v for v in values if await agg.cache.get_project_row(v) is not None}
        what = "project"
    elif kind == "record_type":
        found, what = set(types), "record type"
    else:
        return
    missing = next((v for v in values if v not in found), None)
    if missing is not None:
        raise ValidationError(field=path, reason=f"no {what} {missing}")


def _type_field(field: FieldDef) -> dict[str, Any]:
    kind, member = kind_of(field), member_of(field)
    out: dict[str, Any] = {"name": field.name, "kind": kind}
    if kind == "list":
        out["of"] = kind_of(member) if member.kind is not FieldKind.REFERENCE else "reference"
    if kind != "object":
        extra = {"options": list(member.options), "currency": member.currency,
                 "target_type": member.target_type}  # fmt: skip
        out.update({k: v for k, v in extra.items() if v})
    return out


async def active_types(agg: AggregatorService) -> list[tuple[dict[str, Any], RecordTypeDef]]:
    """Every record type the caller can read, with its definition."""
    rows = await agg.cache.records.list_active_record_types()
    return [(r, RecordTypeDef.from_json(r["schema"])) for r in rows]


async def catalog(agg: AggregatorService) -> RuleCatalog:
    """What a rule can check. A record type's fields are ``record.fields.<name>`` with that
    type's id in ``record_type``; each takes the operators of its kind."""
    choices = _choices(agg)
    projects = {str(p["id"]): p for p in await agg.cache.list_project_rows()}
    return {
        "fields": [
            {"path": f.path, "group": f.group, "label": f.label, "kind": f.kind,
             "ops": list(f.ops), "options": list(choices.get(f.path, f.options))}
            for f in RULE_FIELDS.values()
        ],
        "operators": {kind: list(ops) for kind, ops in OPERATORS.items()},
        "record_types": [
            {"id": str(row["id"]), "name": str(row["name"]), "project_id": str(row["project_id"]),
             "project": project_path(str(row["project_id"]), projects)
             if str(row["project_id"]) in projects else "",
             "fields": [_type_field(f) for f in definition.fields]}
            for row, definition in await active_types(agg)
        ],
    }  # fmt: skip


__all__ = ["RuleCatalog", "active_types", "catalog", "checked"]
