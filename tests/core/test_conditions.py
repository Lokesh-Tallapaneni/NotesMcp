"""Joined conditions: groups of typed rules, what is not there, checks on save, and old ones."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from notesmcp.core.clock import LocalDay
from notesmcp.core.conditions import (
    MAX_GROUPS,
    MAX_RULES,
    Facts,
    RecordFacts,
    Scope,
    checked_conditions,
    from_flat,
    holds,
)
from notesmcp.core.errors import ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.rule_fields import OPERATORS

KOLKATA = LocalDay(zone=ZoneInfo("Asia/Kolkata"))
SCOPE = Scope(KOLKATA, {"p1": frozenset({"p1", "p1a"}), "p2": frozenset({"p2"})}, "Sam")
DEAL = RecordTypeDef(
    name="Deal",
    purpose="",
    fields=(
        FieldDef("title", FieldKind.TEXT),
        FieldDef("stage", FieldKind.ENUM, options=("New", "Won", "Lost")),
        FieldDef("amount", FieldKind.MONEY, currency="EUR"),
        FieldDef("price", FieldKind.MONEY),
        FieldDef("share", FieldKind.PERCENT),
        FieldDef("seats", FieldKind.NUMBER),
        FieldDef("signed", FieldKind.BOOLEAN),
        FieldDef("closes", FieldKind.DATE),
        FieldDef("call", FieldKind.DATETIME),
        FieldDef("labels", FieldKind.LIST, item=FieldDef("label", FieldKind.TEXT)),
        FieldDef("company", FieldKind.REFERENCE, target_type="Company"),
    ),
)
CHOICES = {"event.name": ["item.created", "item.updated", "record.updated"],
           "item.source": ["local", "github"]}  # fmt: skip


def _rule(field: str, op: str, value: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {"field": field, "op": op}
    if value is not None:
        out["value"] = value
    if field.startswith("record.fields."):
        out["record_type"] = "deal"
    return out


def _one(field: str, op: str, value: Any = None) -> dict[str, Any]:
    rules = [_rule(field, op, value)]
    return {"match": "all", "groups": [{"match": "all", "rules": rules}]}


def _record(
    data: dict[str, Any] | None,
    changes: dict[str, Any] | None = None,
    *,
    type_id: str = "deal",
    definition: RecordTypeDef | None = DEAL,
) -> Facts:
    record = RecordFacts(type_id, "p1a", "Acme", False, data, definition)
    who = {"name": "bot", "kind": "agent"}
    return Facts("record.updated", who, changes or {}, record=record)


def _item(event: str = "item.updated", **fields: Any) -> Facts:
    item = {
        "title": "Pay rent",
        "project": "p1",
        "tags": ["Money"],
        "kind": "task",
        "source": "local",
        "assignee": "",
        "priority": "",
        "done": False,
        "due": "",
        **fields,
    }
    return Facts(event, {"name": "You", "kind": "person"}, item=item)  # fmt: skip


@pytest.mark.parametrize(
    ("stored", "field", "op", "value", "expected"),
    [
        # An amount compares as a number in its currency: as text, 900 would be more than 1200.
        ({"amount": {"amount": "1200.00", "currency": "EUR"}}, "amount", "gt",
         {"amount": "900", "currency": "EUR"}, True),
        ({"amount": {"amount": "1200.00", "currency": "EUR"}}, "amount", "is",
         {"amount": "1200", "currency": "EUR"}, True),
        ({"price": {"amount": "5", "currency": "USD"}}, "price", "is_not",
         {"amount": "5", "currency": "EUR"}, False),
        ({"share": 0.25}, "share", "gte", 0.25, True),
        ({"seats": 9}, "seats", "lt", 10, True),
        ({"seats": 9}, "seats", "is", 9.0, True),
        ({"stage": "Won"}, "stage", "any_of", ["Won", "Lost"], True),
        ({"stage": "Won"}, "stage", "none_of", ["Won"], False),
        ({"title": "Acme Renewal"}, "title", "contains", "renew", True),
        ({"title": "Acme Renewal"}, "title", "is", "acme renewal", True),
        ({"title": "Acme Renewal"}, "title", "not_contains", "beta", True),
        ({"signed": False}, "signed", "is", False, True),
        ({"closes": "2026-12-09"}, "closes", "before", "2026-12-10", True),
        ({"closes": "2026-12-10"}, "closes", "after", "2026-12-10", False),
        # 20:00Z on the 9th is the 10th in the server's zone.
        ({"call": "2026-12-09T20:00:00Z"}, "call", "is", "2026-12-10", True),
        ({"call": "2026-12-09T20:00:00Z"}, "call", "after", "2026-12-09", True),
        ({"call": "2026-12-09T20:00:00Z"}, "call", "before", "2026-12-10", False),
        ({"call": "2026-12-09T20:00:00Z"}, "call", "is", "2026-12-10T01:30:00+05:30", True),
        ({"labels": ["Hot", "EU"]}, "labels", "all_of", ["hot", "eu"], True),
        ({"labels": ["Hot"]}, "labels", "none_of", ["cold"], True),
        ({"company": "c1"}, "company", "is", "c1", True),
    ],
)  # fmt: skip
def test_a_value_compares_as_its_kind(
    stored: dict[str, Any], field: str, op: str, value: Any, expected: bool
) -> None:
    assert holds(_one(f"record.fields.{field}", op, value), _record(stored), SCOPE) is expected


NOT_OPS = [("stage", "is_not", "Won"), ("stage", "none_of", ["Won"]),
           ("title", "not_contains", "x"), ("labels", "none_of", ["x"]),
           ("stage", "is", "Won"), ("stage", "not_empty", None)]  # fmt: skip


@pytest.mark.parametrize(("field", "op", "value"), NOT_OPS)
def test_a_field_without_a_value_meets_only_is_empty(field: str, op: str, value: Any) -> None:
    facts = _record({})
    assert not holds(_one(f"record.fields.{field}", op, value), facts, SCOPE)
    assert holds(_one(f"record.fields.{field}", "is_empty"), facts, SCOPE)


def test_a_plain_value_kept_in_a_list_field_is_no_value() -> None:
    facts = _record({"labels": "invalid"})
    assert holds(_one("record.fields.labels", "is_empty"), facts, SCOPE)
    assert not holds(_one("record.fields.labels", "not_empty"), facts, SCOPE)


def test_a_list_no_rule_compares_still_knows_whether_it_is_empty() -> None:
    deal = RecordTypeDef("Deal", "", (
        FieldDef("flags", FieldKind.LIST, item=FieldDef("flag", FieldKind.BOOLEAN)),))  # fmt: skip
    for stored, empty in (([True], False), ([], True), ("invalid", True)):
        facts = _record({"flags": stored}, definition=deal)
        assert holds(_one("record.fields.flags", "is_empty"), facts, SCOPE) is empty
        assert holds(_one("record.fields.flags", "not_empty"), facts, SCOPE) is not empty


@pytest.mark.parametrize("raw", [{"match": "some"}, {"match": "some", "groups": []}])
def test_a_wrong_match_is_refused_without_any_group(raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as caught:
        checked_conditions(raw, events=(), types={}, choices=CHOICES, expression=False)
    assert caught.value.field == "conditions.match"


@pytest.mark.parametrize(
    "facts",
    [
        _record({"stage": "New"}, definition=RecordTypeDef("Deal", "", ())),
        _record({"stage": "New"}, type_id="another"),
        _record({"stage": "New"}, definition=None),
        _record(None),
        _item(),
    ],
    ids=["field removed", "another type", "type gone", "values erased", "an item"],
)
@pytest.mark.parametrize(("field", "op", "value"), [*NOT_OPS, ("stage", "is_empty", None)])
def test_a_field_that_is_not_there_never_matches(
    facts: Facts, field: str, op: str, value: Any
) -> None:
    assert not holds(_one(f"record.fields.{field}", op, value), facts, SCOPE)


def test_a_stored_value_of_another_kind_is_no_value_and_never_raises() -> None:
    odd = _record({"seats": "many", "amount": "12", "closes": 5, "call": "soon", "signed": "yes"})
    for field, op, value in (
        ("seats", "gt", 1), ("amount", "is_not", {"amount": "1", "currency": "EUR"}),
        ("closes", "before", "2026-01-01"), ("call", "is_not", "2026-01-01"),
        ("signed", "is", True),
    ):  # fmt: skip
        assert not holds(_one(f"record.fields.{field}", op, value), odd, SCOPE)


def test_changed_to_and_from_read_the_change_not_the_value_now() -> None:
    moved = _record({"stage": "Lost"}, {"stage": ["New", "Won"]})
    assert holds(_one("record.fields.stage", "changed_to", "Won"), moved, SCOPE)
    assert holds(_one("record.fields.stage", "changed_from", "New"), moved, SCOPE)
    assert holds(_one("record.fields.stage", "changed"), moved, SCOPE)
    assert not holds(_one("record.fields.stage", "changed_to", "Lost"), moved, SCOPE)
    assert not holds(_one("record.fields.seats", "changed"), moved, SCOPE)
    renamed = _record({"stage": "Won", "title": "B"}, {"title": ["A", "B"]})
    assert not holds(_one("record.fields.stage", "changed_to", "Won"), renamed, SCOPE)
    filled = _record({"stage": "Won"}, {"stage": [None, "Won"]})
    assert holds(_one("record.fields.stage", "changed_to", "Won"), filled, SCOPE)
    assert not holds(_one("record.fields.stage", "changed_from", "New"), filled, SCOPE)


@pytest.mark.parametrize(
    ("facts", "field", "op", "value", "expected"),
    [
        (_item(project="p1a"), "item.project", "is", "p1", True),
        (_item(project="p1a"), "item.project", "is_not", "p2", True),
        (_item(project=None), "item.project", "is_not", "p2", False),
        (_item(project=None), "item.project", "is_empty", None, True),
        (_item(), "item.tags", "any_of", ["money"], True),
        (_item(tags=[]), "item.tags", "none_of", ["money"], True),
        (_item(tags=[]), "item.tags", "is_empty", None, True),
        (_item(assignee="sam"), "item.assignee", "is_me", None, True),
        (_item(assignee="Ann"), "item.assignee", "is_not", "Sam", True),
        (_item(assignee=""), "item.assignee", "is_not", "Sam", False),
        (_item(due="2026-12-09T20:00:00+00:00"), "item.due", "is", "2026-12-10", True),
        (_item(done=False), "item.done", "is", False, True),
        (_record({}), "record.project", "is", "p1", True),
        (_record({}), "record.type", "any_of", ["deal"], True),
        (_record({}), "record.archived", "is", False, True),
        (_record({}), "who.kind", "is", "agent", True),
        (_record({}, {"stage": ["New", "Won"]}), "change.fields", "any_of", ["stage"], True),
        (_record({}), "item.title", "not_contains", "x", False),
        (_item(), "record.archived", "is", False, False),
    ],
)
def test_the_fields_of_an_item_and_of_a_record(
    facts: Facts, field: str, op: str, value: Any, expected: bool
) -> None:
    assert holds(_one(field, op, value), facts, SCOPE) is expected


@pytest.mark.parametrize(
    ("won", "big", "eu", "hot", "expected"),
    [(1, 1, 0, 0, True), (0, 0, 1, 1, True), (1, 0, 1, 0, False), (0, 0, 0, 0, False)],
)
def test_two_all_groups_joined_by_any(
    won: int, big: int, eu: int, hot: int, expected: bool
) -> None:
    conditions = {
        "match": "any",
        "groups": [
            {"match": "all", "rules": [_rule("record.fields.stage", "is", "Won"),
                                       _rule("record.fields.seats", "gt", 100)]},
            {"match": "all", "rules": [_rule("record.fields.labels", "any_of", ["eu"]),
                                       _rule("record.fields.labels", "any_of", ["hot"])]},
        ],
    }  # fmt: skip
    facts = _record({"stage": "Won" if won else "New", "seats": 200 if big else 1,
                     "labels": [*(["eu"] if eu else []), *(["hot"] if hot else [])]})  # fmt: skip
    assert holds(conditions, facts, SCOPE) is expected


def _check(raw: Any, *events: str, expression: bool = True) -> dict[str, Any]:
    return checked_conditions(raw, events=events or ("record.updated",), types={"deal": DEAL},
                              choices=CHOICES, expression=expression)  # fmt: skip


def test_what_is_saved_is_canonical_and_a_bare_amount_takes_the_fields_currency() -> None:
    raw = {"groups": [{"rules": [_rule("record.fields.amount", "gt", 900)]}], "expression": " x "}
    assert _check(raw) == {
        "match": "all",
        "groups": [{"match": "all", "rules": [
            {"field": "record.fields.amount", "op": "gt", "record_type": "deal",
             "value": {"amount": "900", "currency": "EUR"}}]}],
        "expression": "x",
    }  # fmt: skip
    assert _check({}) == {} == _check({"groups": [], "match": "any"})


R = "conditions.groups[0].rules[0]"


@pytest.mark.parametrize(
    ("raw", "field", "says"),
    [
        ({"projects": ["p1"]}, "conditions", "unknown key projects"),
        ({"match": "some", "groups": [{"rules": []}]}, "conditions.match", '"all" or "any"'),
        ({"groups": "x"}, "conditions.groups", "a list of 1"),
        ({"groups": {}}, "conditions.groups", "a list of 1"),
        ({"groups": False}, "conditions.groups", "a list of 1"),
        ({"groups": [{"rules": []}]}, "conditions.groups[0].rules", "a list of 1"),
        ({"groups": [7]}, "conditions.groups[0]", "an object"),
        ({"groups": [{"rules": [7]}]}, R, "an object"),
        (_one("item.colour", "is", "red"), f"{R}.field", "no field item.colour"),
        (_one("record.fields.nope", "is", "x"), f"{R}.field", "Deal has no field nope"),
        (_one("record.fields.stage", "gt", "Won"), f"{R}.op", "takes one of is, is_not"),
        (_one("record.fields.stage", "is", "Win"), f"{R}.value", "one of New, Won, Lost"),
        (_one("record.fields.seats", "is", "9"), f"{R}.value", "a number"),
        (_one("record.fields.seats", "is", True), f"{R}.value", "a number"),
        (_one("record.fields.price", "is", 9), f"{R}.value", "currency"),
        (_one("record.fields.closes", "is", "soon"), f"{R}.value", "a day such as"),
        (_one("record.fields.call", "is", "2026-12-09T10:00"), f"{R}.value", "its offset"),
        (_one("record.fields.stage", "any_of", "Won"), f"{R}.value", "a list of 1 to"),
        (_one("record.fields.stage", "any_of", []), f"{R}.value", "a list of 1 to"),
        (_one("record.fields.stage", "is_empty", "Won"), f"{R}.value", "takes no value"),
        (_one("record.fields.title", "is", "x" * 501), f"{R}.value", "at most 500"),
        (_one("record.fields.title", "is"), f"{R}.value", "some text"),
        ({"groups": [{"rules": [{"field": "record.fields.stage", "op": "is", "value": "Won"}]}]},
         f"{R}.record_type", "the id of the record type"),
        ({"groups": [{"rules": [_rule("who.name", "is", "x")] * (MAX_RULES + 1)}]},
         "conditions.groups[0].rules", f"1 to {MAX_RULES}"),
        ({"groups": [{"rules": [_rule("who.name", "is", "x")]}] * (MAX_GROUPS + 1)},
         "conditions.groups", f"1 to {MAX_GROUPS}"),
        ({"expression": "x" * 501}, "conditions.expression", "at most 500"),
    ],
)  # fmt: skip
def test_a_wrong_rule_is_named_by_its_path(raw: Any, field: str, says: str) -> None:
    with pytest.raises(ValidationError) as err:
        _check(raw)
    assert err.value.field == field and says in err.value.reason


def test_a_webhook_takes_no_expression() -> None:
    with pytest.raises(ValidationError):
        _check({"expression": "true"}, expression=False)


@pytest.mark.parametrize(
    ("conditions", "event", "allowed"),
    [
        (_one("item.title", "is", "x"), "record.created", False),
        (_one("record.archived", "is", True), "item.created", False),
        (_one("item.title", "is", "x"), "item.deleted", False),
        (_one("record.fields.stage", "changed_to", "Won"), "record.created", False),
        (_one("record.fields.stage", "changed_to", "Won"), "record.updated", True),
        (_one("change.fields", "any_of", ["title"]), "item.created", False),
        (_one("event.name", "is", "item.created"), "item.updated", False),
        (_one("who.kind", "is", "agent"), "record.deleted", True),
        ({"match": "any", "groups": [*_one("item.title", "is", "x")["groups"],
                                     *_one("record.archived", "is", True)["groups"]]},
         "record.created", True),
    ],
)  # fmt: skip
def test_an_event_the_rules_would_never_let_through_is_refused(
    conditions: dict[str, Any], event: str, allowed: bool
) -> None:
    if allowed:
        assert _check(conditions, event)
        return
    with pytest.raises(ValidationError) as err:
        _check(conditions, event)
    assert err.value.field == R and event in err.value.reason


# Conditions stored before joined ones: the cases their own check was tested with -------------


def _old(event: str = "item.completed", who: str = "agent", fields: Any = (), **item: Any) -> Facts:
    base = _item(event, **item)
    assert base.item is not None
    return Facts(event, {"name": "x", "kind": who}, {f: [None, 1] for f in fields}, base.item)


@pytest.mark.parametrize(
    ("stored", "facts", "passes"),
    [
        ({}, _old(), True),
        ({"projects": ["p2"]}, _old(), False),
        ({"projects": ["p2", "p1"]}, _old(project="p1a"), True),
        ({"tags_any": ["money", "rent"]}, _old(), True),
        ({"tags_all": ["money", "rent"]}, _old(), False),
        ({"tags_all": ["money"]}, _old(), True),
        ({"who": ["person"]}, _old(), False),
        ({"who": ["person", "agent"]}, _old(), True),
        ({"sources": ["github"]}, _old(), False),
        ({"kind": "note"}, _old(), False),
        ({"kind": "task", "who": ["agent"]}, _old(), True),
        ({"assignee": "none"}, _old(assignee="Ann"), False),
        ({"assignee": "none"}, _old(), True),
        ({"assignee": "set"}, _old(), False),
        ({"assignee": "me"}, _old(assignee="sam"), True),
        ({"assignee": "me"}, _old(assignee="Ann"), False),
        ({"changed_fields": ["due_at"]}, _old("item.updated", fields=["title"]), False),
        ({"changed_fields": ["due_at"]}, _old("item.updated", fields=["due_at"]), True),
        ({"changed_fields": ["due_at"]}, _old("item.completed", fields=["done"]), True),
        ({"changed_fields": ["due_at"], "kind": "note"}, _old("item.completed"), False),
    ],
)
@pytest.mark.parametrize("events", [("item.updated",), ("item.completed", "item.updated")])
def test_old_flat_conditions_keep_their_meaning(
    stored: dict[str, Any], facts: Facts, passes: bool, events: tuple[str, ...]
) -> None:
    if facts.event not in events:
        pytest.skip("such an automation never sees this event")
    assert holds(from_flat(stored, events), facts, SCOPE) is passes


def test_the_expression_and_newer_conditions_are_read_as_they_are() -> None:
    assert from_flat({"kind": "task", "expression": "x"}, ())["expression"] == "x"
    assert from_flat({"expression": "x"}, ()) == {"expression": "x"}
    new = _one("item.kind", "is", "task")
    assert from_flat(new, ("item.updated",)) == new


def test_a_clock_change_day_is_a_whole_day() -> None:
    berlin = Scope(LocalDay(zone=ZoneInfo("Europe/Berlin")))
    # 25 October 2026 has 25 hours in Berlin: 22:30Z is still that day, 23:30Z the next.
    for hour, same in ((22, True), (23, False)):
        at = datetime(2026, 10, 25, hour, 30, tzinfo=UTC).isoformat()
        assert holds(_one("record.fields.call", "is", "2026-10-25"), _record({"call": at}),
                     berlin) is same  # fmt: skip


ODD = [None, "", "x", "1", "2026-12-09", "2026-12-09T20:00:00Z", "9999-12-31", "0001-01-01", 0, 9,
       -1.5, 10**400, True, [], ["x", None, 3, {}], {}, {"amount": "1", "currency": "EUR"},
       {"amount": [], "currency": 5}]  # fmt: skip


@pytest.mark.parametrize("zone", ["Asia/Kolkata", "America/New_York"])
@pytest.mark.parametrize("kind", list(FieldKind))
def test_no_saved_rule_raises_whatever_the_field_and_its_values_became(
    kind: FieldKind, zone: str
) -> None:
    """A type edit may change a field's kind under a saved rule: one that raised stopped its
    automation, and every webhook, from delivering."""
    field = FieldDef("f", kind, options=("x",), item=FieldDef("i", FieldKind.TEXT))
    now = RecordTypeDef("Deal", "", (field,))
    scope = Scope(LocalDay(zone=ZoneInfo(zone)))
    ops = sorted({op for found in OPERATORS.values() for op in found})
    for op in ops:
        for value in ODD:
            for stored in ODD:
                facts = _record({"f": stored}, {"f": [stored, stored]}, definition=now)
                assert holds(_one("record.fields.f", op, value), facts, scope) in (True, False)


def test_a_rule_its_field_no_longer_takes_does_not_hold() -> None:
    now = RecordTypeDef("Deal", "", (FieldDef("f", FieldKind.NUMBER),))
    for op, value in (("contains", "1"), ("not_contains", "9"), ("none_of", ["x"])):
        assert not holds(
            _one("record.fields.f", op, value), _record({"f": 12}, definition=now), SCOPE
        )
    tags = RecordTypeDef(
        "Deal", "", (FieldDef("f", FieldKind.LIST, item=FieldDef("i", FieldKind.NUMBER)),)
    )
    listed = _record({"f": [12]}, definition=tags)
    assert not holds(_one("record.fields.f", "none_of", ["cold"]), listed, SCOPE)


def test_the_last_day_of_the_calendar_compares() -> None:
    last = _record({"closes": "9999-12-31", "seats": 1})
    assert holds(_one("record.fields.closes", "is", "9999-12-31"), last, SCOPE)
    assert holds(_one("record.fields.closes", "after", "2026-12-31"), last, SCOPE)
    assert not holds(_one("record.fields.closes", "after", "9999-12-31"), last, SCOPE)
