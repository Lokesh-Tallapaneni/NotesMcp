"""Joined conditions: groups of rules that automations and webhooks check in one way.

``{"match": "any", "groups": [{"match": "all", "rules": [{"field": "item.priority", "op": "is",
"value": "high"}]}]}``: every rule of an "all" group must hold, one of an "any" group; the groups
join the same way. A rule on a record type's own field names the type in ``record_type``.

What is not there never matches. A rule about an item does not hold for a record's event (nor the
other way round), nor one about a field the record's type does not have, whatever its operator. A
field with no value meets only ``is_empty``, so "is not Won" does not hold for a deal with no
stage. A list that is there but empty (an item without tags) does meet ``none_of``.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, TypedDict

from notesmcp.core.clock import LocalDay
from notesmcp.core.errors import ValidationError
from notesmcp.core.record_values import RuleError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.rule_fields import (
    CHANGE_OPS,
    MANY_VALUES,
    MAX_VALUES,
    OPERATORS,
    RECORD_FIELD_PREFIX,
    RULE_FIELDS,
    VALUELESS,
    RuleField,
    checked_value,
    compare,
    kind_of,
    member_of,
    readers,
    record_rule_field,
)

MATCHES: Final[tuple[str, ...]] = ("all", "any")
MAX_GROUPS: Final[int] = 10
MAX_RULES: Final[int] = 20
MAX_EXPRESSION_CHARS: Final[int] = 500


class Conditions(TypedDict, total=False):
    """Checked conditions as they are stored; none of its keys when every event passes."""

    match: str
    groups: list[dict[str, Any]]
    expression: str


@dataclass(frozen=True, slots=True)
class RecordFacts:
    """The record an event is about; ``data`` is None once a deleted record's values are gone."""

    type_id: str
    project_id: str
    title: str
    archived: bool | None
    data: Mapping[str, Any] | None
    definition: RecordTypeDef | None


@dataclass(frozen=True, slots=True)
class Facts:
    """What the rules can read of one event. ``item`` holds the item rule fields by name; it is
    None for a record's event and for an item deleted for good. ``changes`` is each changed
    field's value before and after (none for an event that is not an edit)."""

    event: str
    who: Mapping[str, str]
    changes: Mapping[str, Sequence[Any]] = field(default_factory=dict)
    item: Mapping[str, Any] | None = None
    record: RecordFacts | None = None


@dataclass(frozen=True, slots=True)
class Scope:
    """What the rules are read against: each named project with its sub-projects, the owner's name
    as an assignee, and the server's days."""

    day: LocalDay
    projects: Mapping[str, frozenset[str]] = field(default_factory=dict)
    me: str = ""


class _Absent:
    """The event has no such field: no rule on it holds."""


_ABSENT: Final = _Absent()


def rules_of(conditions: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every rule of checked conditions, in order."""
    return [rule for group in conditions.get("groups", ()) for rule in group["rules"]]


def project_ids_of(conditions: Mapping[str, Any]) -> list[str]:
    """The projects the rules name, whose sub-projects count too."""
    found: list[str] = []
    for rule in rules_of(conditions):
        spec = RULE_FIELDS.get(rule["field"])
        if spec is not None and spec.kind == "project" and "value" in rule:
            value = rule["value"]
            found.extend(value if isinstance(value, list) else [value])
    return list(dict.fromkeys(found))


# Evaluating ----------------------------------------------------------------------------------


def _subject(rule: Mapping[str, Any], facts: Facts) -> tuple[Any, str, FieldDef | None, str]:
    """The raw value a rule reads, its kind, a record field's definition and its logged name."""
    path = str(rule["field"])
    if path.startswith(RECORD_FIELD_PREFIX):
        name, record = path.removeprefix(RECORD_FIELD_PREFIX), facts.record
        if (
            record is None
            or record.data is None
            or record.definition is None
            or record.type_id != rule.get("record_type")
        ):
            return _ABSENT, "", None, ""
        definition = record.definition.field(name)
        if definition is None:
            return _ABSENT, "", None, ""
        return record.data.get(name), kind_of(definition), definition, name
    spec = RULE_FIELDS.get(path)
    if spec is None:
        return _ABSENT, "", None, ""
    part, _, name = path.partition(".")
    value: Any = _ABSENT
    if part == "event":
        value = facts.event
    elif part == "who":
        value = facts.who.get(name)
    elif part == "change":
        value = list(facts.changes)
    elif part == "item" and facts.item is not None:
        value = facts.item.get(name)
    elif part == "record" and facts.record is not None:
        record = facts.record
        value = {"type": record.type_id, "project": record.project_id, "title": record.title,
                 "archived": record.archived}[name]  # fmt: skip
    return value, spec.kind, None, spec.logged_as


def _holds(rule: Mapping[str, Any], facts: Facts, scope: Scope) -> bool:
    raw, kind, definition, logged_as = _subject(rule, facts)
    if raw is _ABSENT:
        return False
    op, want = str(rule["op"]), rule.get("value")
    if op in CHANGE_OPS:
        change = facts.changes.get(logged_as)
        if change is None or op == "changed":
            return change is not None
        raw, op = change[1 if op == "changed_to" else 0], "is"
    if op not in OPERATORS[kind]:
        return False  # the field changed its kind since the rule was saved
    if kind == "list":
        return _list_holds(op, raw, want, definition, scope)
    if kind == "object":  # a group of fields, or a list of values no rule compares
        lists = definition is not None and definition.kind is FieldKind.LIST
        held = isinstance(raw, list | tuple if lists else Mapping) and bool(raw)
        return held == (op == "not_empty")
    read = readers(scope.day)[kind]
    have = read(raw)
    if op in {"is_empty", "not_empty"}:
        return (have is None) == (op == "is_empty")
    if have is None:
        return False
    if op == "is_me":
        return bool(scope.me) and have == read(scope.me)
    if kind == "project":
        within = [have in scope.projects.get(str(w), ()) for w in _several(want)]
        return any(within) == (op in {"is", "any_of"})
    if op in MANY_VALUES:
        wants = [read(w) for w in _several(want)]
        if op == "none_of" and None in wants:
            return False  # a value of another kind: the field is neither it nor "not it"
        return (have in wants) == (op == "any_of")
    wanted = read(want)
    return wanted is not None and compare(op, kind, have, wanted, scope.day)


def _several(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _list_holds(op: str, raw: Any, want: Any, definition: FieldDef | None, scope: Scope) -> bool:
    if op in {"is_empty", "not_empty"}:
        return (isinstance(raw, list | tuple) and bool(raw)) == (op == "not_empty")
    if not isinstance(raw, list | tuple):
        return False  # no value at all, which "none of" does not match either
    kind = kind_of(member_of(definition)) if definition is not None else "text"
    read = readers(scope.day)["reference" if kind == "list" else kind]
    have = {read(v) for v in raw} - {None}
    wanted = {read(w) for w in _several(want)}
    if op != "any_of" and None in wanted:
        return False
    if op == "all_of":
        return wanted <= have
    return bool(wanted & have) == (op == "any_of")


def holds(conditions: Mapping[str, Any], facts: Facts, scope: Scope) -> bool:
    """Whether an event meets ``conditions`` (checked ones; the expression is not looked at)."""
    groups = conditions.get("groups")
    if not groups:
        return True
    joined = (_join(g["match"], [_holds(r, facts, scope) for r in g["rules"]]) for g in groups)
    return _join(conditions.get("match", "all"), list(joined))


def _join(match: str, results: Sequence[bool]) -> bool:
    return all(results) if match == "all" else any(results)


# Checking what is saved ----------------------------------------------------------------------


def record_type_ids(raw: Mapping[str, Any]) -> list[str]:
    """The record types unchecked conditions name, to be looked up before they are checked."""
    found: list[str] = []
    groups = raw.get("groups")
    for group in groups if isinstance(groups, list) else ():
        rules = group.get("rules") if isinstance(group, Mapping) else None
        for rule in rules if isinstance(rules, list) else ():
            if not isinstance(rule, Mapping):
                continue
            values = [rule.get("record_type")]
            if rule.get("field") == "record.type":
                values += _several(rule.get("value"))
            found.extend(v for v in values if isinstance(v, str))
    return list(dict.fromkeys(found))


def _fail(path: str, reason: str) -> ValidationError:
    return ValidationError(field=path, reason=reason)


def _known(raw: Any, keys: Collection[str], path: str) -> Mapping[str, Any]:
    if not isinstance(raw, Mapping):
        raise _fail(path, f"an object with {', '.join(keys)}")
    unknown = sorted(set(raw) - set(keys))
    if unknown:
        raise _fail(path, f"unknown key {unknown[0]}; known: {', '.join(keys)}")
    return raw


def _match(raw: Mapping[str, Any], path: str) -> str:
    match = raw.get("match", "all")
    if match not in MATCHES:
        raise _fail(f"{path}.match", '"all" or "any"')
    return str(match)


def _items(raw: Mapping[str, Any], key: str, limit: int, path: str) -> list[Any]:
    found = raw.get(key)
    if not isinstance(found, list) or not 1 <= len(found) <= limit:
        raise _fail(f"{path}.{key}", f"a list of 1 to {limit} {key}")
    return found


def _rule_field(
    rule: Mapping[str, Any], path: str, types: Mapping[str, RecordTypeDef]
) -> tuple[RuleField, FieldDef | None]:
    name = rule.get("field")
    if not isinstance(name, str):
        raise _fail(f"{path}.field", f"one of {', '.join(RULE_FIELDS)} or record.fields.<name>")
    if not name.startswith(RECORD_FIELD_PREFIX):
        if name not in RULE_FIELDS:
            raise _fail(f"{path}.field", f"no field {name}; one of {', '.join(RULE_FIELDS)} or "
                                         "record.fields.<name>")  # fmt: skip
        if rule.get("record_type") is not None:
            raise _fail(f"{path}.record_type", "only for a record.fields.<name> field")
        return RULE_FIELDS[name], None
    definition = types.get(str(rule.get("record_type")))
    if definition is None:
        raise _fail(f"{path}.record_type", "the id of the record type the field belongs to")
    field_name = name.removeprefix(RECORD_FIELD_PREFIX)
    found = record_rule_field(definition, field_name)
    if found is None:
        fields = ", ".join(f.name for f in definition.fields)
        raise _fail(f"{path}.field", f"{definition.name} has no field {field_name}; it has "
                                     f"{fields}")  # fmt: skip
    return found, definition.field(field_name)


def _checked_rule(
    raw: Any, path: str, types: Mapping[str, RecordTypeDef], choices: Mapping[str, Sequence[str]]
) -> dict[str, Any]:
    rule = _known(raw, ("field", "op", "value", "record_type"), path)
    spec, definition = _rule_field(rule, path, types)
    op = rule.get("op")
    if op not in spec.ops:
        raise _fail(f"{path}.op", f"{spec.path} takes one of {', '.join(spec.ops)}")
    out: dict[str, Any] = {"field": spec.path, "op": op}
    if definition is not None:
        out["record_type"] = rule["record_type"]
    value = rule.get("value")
    if op in VALUELESS:
        if value is not None:
            raise _fail(f"{path}.value", f"{op} takes no value")
        return out
    member = member_of(definition) if definition is not None else None
    # change.fields also names a record type's own fields, so its options only guide the page.
    options = () if spec.path == "change.fields" else tuple(choices.get(spec.path, spec.options))
    kind = kind_of(member) if member is not None and spec.kind == "list" else spec.kind
    kind = "text" if kind == "list" else kind
    currency = member.currency if member is not None else None
    many = value if op in MANY_VALUES else [value]
    if not isinstance(many, list) or not 1 <= len(many) <= MAX_VALUES:
        raise _fail(f"{path}.value", f"{spec.path}: a list of 1 to {MAX_VALUES} values")
    checked = []
    for one in many:
        try:
            checked.append(checked_value(kind, one, options=options, currency=currency))
        except RuleError as exc:
            raise _fail(f"{path}.value", f"{spec.path}: expected {exc.expected}") from exc
    out["value"] = checked if op in MANY_VALUES else checked[0]
    return out


def checked_conditions(
    raw: Any,
    *,
    events: Sequence[str],
    types: Mapping[str, RecordTypeDef],
    choices: Mapping[str, Sequence[str]],
    expression: bool,
) -> Conditions:
    """``raw`` as stored; a ValidationError names the rule by its path and says what was expected.

    ``types`` are the record types ``raw`` names, by id; ``choices`` the values only the server
    knows (its events, its sources), by field path. ``expression``: whether a free expression may
    go with the rules. A rule one of ``events`` could never meet is refused, since that event
    would silently never be sent."""
    keys = ("match", "groups", "expression") if expression else ("match", "groups")
    given = _known(raw, keys, "conditions")
    out: Conditions = {}
    if not isinstance(given.get("groups", []), list):
        raise _fail("conditions.groups", f"a list of 1 to {MAX_GROUPS} groups")
    match = _match(given, "conditions")
    if given.get("groups"):
        out["match"] = match
        out["groups"] = []
        for g, group_raw in enumerate(_items(given, "groups", MAX_GROUPS, "conditions")):
            path = f"conditions.groups[{g}]"
            group = _known(group_raw, ("match", "rules"), path)
            rules = [
                _checked_rule(rule, f"{path}.rules[{r}]", types, choices)
                for r, rule in enumerate(_items(group, "rules", MAX_RULES, path))
            ]
            out["groups"].append({"match": _match(group, path), "rules": rules})
        for event in events:
            blocked = _never_meets(out, event)
            if blocked is not None:
                path, reason = blocked
                raise _fail(path, f"{event} can never meet this rule ({reason}); leave out the "
                                  "event, or put rules about different events in groups joined "
                                  'by "any"')  # fmt: skip
    text = given.get("expression")
    if text not in (None, ""):
        if not isinstance(text, str) or len(text) > MAX_EXPRESSION_CHARS:
            raise _fail("conditions.expression",
                        f"an expression of at most {MAX_EXPRESSION_CHARS} characters")  # fmt: skip
        out["expression"] = text.strip()
    return out


# Events that carry each changed field's value before and after.
_NOT_EDITS: Final = frozenset(
    {"item.created", "item.deleted", "comment.created", "record.created", "record.archived",
     "record.restored", "record.deleted"}
)  # fmt: skip


def _blocks(rule: Mapping[str, Any], event: str) -> str | None:
    """Why ``event`` can never meet ``rule``, or None when it might."""
    path, op = str(rule["field"]), rule["op"]
    part = path.partition(".")[0]
    if part == "event":
        # The event is all this rule reads, so it is decided here.
        met = _holds(rule, Facts(event, {}), Scope(LocalDay()))
        return None if met else "another event"
    if part == "item" and event == "item.deleted":
        return "an item deleted for good keeps only its id"
    if part in {"item", "record"} and event.startswith("record.") != (part == "record"):
        return f"it is about {'a record' if part == 'record' else 'an item'}"
    needs_change = op in CHANGE_OPS or (path == "change.fields" and op != "none_of")
    return "this event changes no field" if needs_change and event in _NOT_EDITS else None


def _never_meets(conditions: Mapping[str, Any], event: str) -> tuple[str, str] | None:
    """The first rule that keeps ``event`` out for good, as its path and why; None when it can
    meet the conditions."""
    dead: list[tuple[str, str] | None] = []
    for g, group in enumerate(conditions["groups"]):
        blocked = [
            (f"conditions.groups[{g}].rules[{r}]", why) if (why := _blocks(rule, event)) else None
            for r, rule in enumerate(group["rules"])
        ]
        dead.append(_first_blocked(group["match"], blocked))
    return _first_blocked(conditions["match"], dead)


def _first_blocked(match: str, blocked: Sequence[tuple[str, str] | None]) -> tuple[str, str] | None:
    found = [b for b in blocked if b is not None]
    return found[0] if found and (match == "all" or len(found) == len(blocked)) else None


# What was stored before ----------------------------------------------------------------------

_FLAT_KEYS: Final = frozenset(
    {"projects", "tags_any", "tags_all", "who", "sources", "kind", "assignee", "changed_fields"}
)
_ASSIGNEE_OPS: Final = {"me": "is_me", "set": "not_empty", "none": "is_empty"}


def from_flat(stored: Mapping[str, Any], events: Sequence[str]) -> dict[str, Any]:
    """Conditions stored before joined ones (a flat set that all had to hold) as the groups that
    mean the same; newer ones as they are. The old ``changed_fields`` narrowed only
    ``item.updated``: any other event passed it."""
    if not _FLAT_KEYS & set(stored):
        return dict(stored)
    rules: list[dict[str, Any]] = [
        {"field": path, "op": op, "value": stored[key]}
        for key, path, op in (
            ("projects", "item.project", "any_of"),
            ("tags_any", "item.tags", "any_of"),
            ("tags_all", "item.tags", "all_of"),
            ("who", "who.kind", "any_of"),
            ("sources", "item.source", "any_of"),
            ("kind", "item.kind", "is"),
        )
        if stored.get(key)
    ]
    if stored.get("assignee"):
        rules.append({"field": "item.assignee", "op": _ASSIGNEE_OPS[stored["assignee"]]})
    groups = []
    if stored.get("changed_fields"):
        changed = {"field": "change.fields", "op": "any_of", "value": stored["changed_fields"]}
        if set(events) == {"item.updated"}:
            rules.append(changed)
        else:
            other = {"field": "event.name", "op": "is_not", "value": "item.updated"}
            groups.append({"match": "any", "rules": [other, changed]})
    if rules:
        groups.insert(0, {"match": "all", "rules": rules})
    out: dict[str, Any] = {"match": "all", "groups": groups}
    if stored.get("expression"):
        out["expression"] = stored["expression"]
    return out


__all__ = [
    "MATCHES",
    "MAX_EXPRESSION_CHARS",
    "MAX_GROUPS",
    "MAX_RULES",
    "Conditions",
    "Facts",
    "RecordFacts",
    "Scope",
    "checked_conditions",
    "from_flat",
    "holds",
    "project_ids_of",
    "record_type_ids",
    "rules_of",
]
