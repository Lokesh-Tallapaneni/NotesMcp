"""The fields a rule can check, the operators each kind takes, and how two values compare.

A value is compared as its kind: an amount as a decimal in its currency, a moment as an instant or
as the day it falls on in the server's zone, a choice exactly, text without regard to case. Nothing
here raises on a stored value: one that cannot be read as its kind counts as no value.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from notesmcp.core.clock import LocalDay
from notesmcp.core.record_values import (
    MONEY_EXAMPLE,
    RuleError,
    check_money,
    has_offset,
)
from notesmcp.core.records import TEXT_KINDS, FieldDef, FieldKind, RecordTypeDef
from notesmcp.core.sync_changes import DIFF_FIELDS

RECORD_FIELD_PREFIX: Final[str] = "record.fields."
MAX_VALUES: Final[int] = 50
MAX_VALUE_CHARS: Final[int] = 500

_EMPTY: Final = ("is_empty", "not_empty")
_CHANGED_TO: Final = ("changed_to", "changed_from")
_CHANGE: Final = ("changed", *_CHANGED_TO)
_ONE: Final = ("is", "is_not", "any_of", "none_of")
_NUMBER_OPS: Final = ("is", "is_not", "gt", "gte", "lt", "lte")
# Every operator a kind of field takes, in the order the page offers them.
OPERATORS: Final[dict[str, tuple[str, ...]]] = {
    "text": (*_ONE, "contains", "not_contains", *_EMPTY, *_CHANGE),
    "enum": (*_ONE, *_EMPTY, *_CHANGE),
    "boolean": ("is", *_EMPTY, *_CHANGE),
    "number": (*_NUMBER_OPS, *_EMPTY, *_CHANGE),
    "percent": (*_NUMBER_OPS, *_EMPTY, *_CHANGE),
    "money": (*_NUMBER_OPS, *_EMPTY, *_CHANGE),
    "date": ("is", "is_not", "before", "after", *_EMPTY, *_CHANGE),
    "datetime": ("is", "is_not", "before", "after", *_EMPTY, *_CHANGE),
    "reference": (*_ONE, *_EMPTY, *_CHANGE),
    "list": ("any_of", "all_of", "none_of", *_EMPTY, "changed"),
    "object": (*_EMPTY, "changed"),
    "project": (*_ONE, *_EMPTY, *_CHANGE),
    "record_type": _ONE,
    "person": ("is_me", *_ONE, *_EMPTY),
}
VALUELESS: Final[frozenset[str]] = frozenset({*_EMPTY, "changed", "is_me"})
MANY_VALUES: Final[frozenset[str]] = frozenset({"any_of", "all_of", "none_of"})
CHANGE_OPS: Final[frozenset[str]] = frozenset(_CHANGE)

# What a change to an item can name, in change.fields and in its before and after.
ITEM_CHANGE_FIELDS: Final[tuple[str, ...]] = (
    *DIFF_FIELDS, "tags", "priority", "plan", "repeat", "pinned",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class RuleField:
    """One field a rule can check: its path, its kind and the operators it takes."""

    path: str
    group: str
    label: str
    kind: str
    ops: tuple[str, ...]
    options: tuple[str, ...] = ()
    # The name the change log gives this field, where a change to it is logged with its values.
    logged_as: str = ""


def _field(
    path: str, group: str, label: str, kind: str, *,
    options: tuple[str, ...] = (), logged_as: str = "", may_be_empty: bool = False,
) -> RuleField:  # fmt: skip
    ops = tuple(
        op
        for op in OPERATORS[kind]
        if (may_be_empty or op not in _EMPTY) and (logged_as or op not in CHANGE_OPS)
    )
    return RuleField(path, group, label, kind, ops, options, logged_as)


WHO_KINDS: Final[tuple[str, ...]] = ("person", "agent", "source", "system")
_FIELDS: Final[tuple[RuleField, ...]] = (
    _field("event.name", "Change", "Event", "enum"),
    _field("who.kind", "Change", "Changed by", "enum", options=WHO_KINDS),
    _field("who.name", "Change", "Changed by (name)", "text"),
    _field("change.fields", "Change", "Changed fields", "list", options=ITEM_CHANGE_FIELDS),
    _field("item.title", "Item", "Title", "text", logged_as="title"),
    _field("item.project", "Item", "Project", "project", logged_as="project_id", may_be_empty=True),
    _field("item.tags", "Item", "Tags", "list", logged_as="tags", may_be_empty=True),
    _field("item.kind", "Item", "Task or note", "enum", options=("task", "note")),
    _field("item.source", "Item", "Source", "enum"),
    _field("item.assignee", "Item", "Assignee", "person", may_be_empty=True),
    _field("item.priority", "Item", "Priority", "enum", options=("high", "medium", "low"),
           logged_as="priority", may_be_empty=True),
    _field("item.done", "Item", "Done", "boolean", logged_as="done"),
    _field("item.due", "Item", "Due", "datetime", logged_as="due_at", may_be_empty=True),
    _field("record.type", "Record", "Record type", "record_type"),
    _field("record.project", "Record", "Project", "project"),
    _field("record.title", "Record", "Title", "text"),
    _field("record.archived", "Record", "Archived", "boolean"),
)  # fmt: skip
RULE_FIELDS: Final[dict[str, RuleField]] = {f.path: f for f in _FIELDS}


def kind_of(field: FieldDef) -> str:
    """The kind of rule a record type's field takes."""
    if field.kind in TEXT_KINDS:
        return "text"
    if field.kind is FieldKind.LIST:
        scalar = field.item is not None and field.item.kind in {
            *TEXT_KINDS, FieldKind.ENUM, FieldKind.NUMBER, FieldKind.REFERENCE, FieldKind.DATE,
        }  # fmt: skip
        return "list" if scalar else "object"
    if field.kind is FieldKind.REFERENCE and field.many:
        return "list"
    return field.kind.value


def member_of(field: FieldDef) -> FieldDef:
    """What one value of a list field is: the list's item, or the reference itself."""
    return field.item if field.item is not None else field


def record_rule_field(definition: RecordTypeDef, name: str) -> RuleField | None:
    """The rule field of a record type's own field ``name``; None when the type has none."""
    field = definition.field(name)
    if field is None:
        return None
    kind = kind_of(field)
    options = member_of(field).options if kind in {"enum", "list"} else ()
    return RuleField(RECORD_FIELD_PREFIX + name, definition.name, name, kind, OPERATORS[kind],
                     options, name)  # fmt: skip


# Values --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Day:
    """A whole calendar day in the server's zone."""

    date: date


def _text(value: Any) -> str | None:
    text = value.strip().casefold() if isinstance(value, str) else ""
    return text or None


def _exact(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _money(value: Any) -> tuple[str, Decimal] | None:
    if not isinstance(value, Mapping):
        return None
    amount, currency = _number(value.get("amount")), value.get("currency")
    return (currency, amount) if amount is not None and isinstance(currency, str) else None


def _date(value: Any) -> Day | None:
    try:
        return Day(date.fromisoformat(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def _moment(value: Any, day: LocalDay) -> Day | datetime | None:
    """A moment, or the whole day a value without a time names."""
    if not isinstance(value, str) or not value:
        return None
    if len(value) == 10:
        return _date(value)
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=day.zone)


def readers(day: LocalDay) -> dict[str, Callable[[Any], Any]]:
    """How each kind's stored value is read for comparing (None: no value)."""
    return {
        "text": _text,
        "person": _text,
        "enum": _exact,
        "reference": _exact,
        "project": _exact,
        "record_type": _exact,
        "boolean": lambda v: v if isinstance(v, bool) else None,
        "number": _number,
        "percent": _number,
        "money": _money,
        "date": _date,
        "datetime": lambda v: _moment(v, day),
    }


def _start(at: date, later: int, day: LocalDay) -> datetime:
    """When the day ``later`` days after ``at`` starts; the calendar's first and last days have
    no instant before or after them, so those stop at its ends."""
    try:
        return day.start_of(at + timedelta(days=later))
    except OverflowError:
        return (datetime.max if at.year > 1 else datetime.min).replace(tzinfo=UTC)


def _span(value: Day | datetime, day: LocalDay) -> tuple[datetime, datetime]:
    """The first instant of ``value`` and the first one after it (an instant is its own span)."""
    if isinstance(value, Day):
        return _start(value.date, 0, day), _start(value.date, 1, day)
    return value, value


def _compare_times(op: str, have: Day | datetime, want: Day | datetime, day: LocalDay) -> bool:
    (start, _), (want_start, want_end) = _span(have, day), _span(want, day)
    if op == "before":
        return start < want_start
    if isinstance(want, Day):
        if op == "after":
            return start >= want_end
        same = want_start <= start < want_end
    else:
        if op == "after":
            return start > want_start
        same = start == want_start
    return same if op == "is" else not same


def compare(op: str, kind: str, have: Any, want: Any, day: LocalDay) -> bool:
    """Whether a value that is there meets ``op`` with ``want``, both read as ``kind``."""
    if kind in {"date", "datetime"}:
        return _compare_times(op, have, want, day)
    if kind == "money":
        if have[0] != want[0]:
            return False  # another currency: neither more, less, the same nor different
        have, want = have[1], want[1]
    match op:
        case "is":
            return bool(have == want)
        case "is_not":
            return bool(have != want)
        case "contains":
            return want in have
        case "not_contains":
            return want not in have
        case "gt":
            return bool(have > want)
        case "gte":
            return bool(have >= want)
        case "lt":
            return bool(have < want)
        case "lte":
            return bool(have <= want)
    raise ValueError(f"unknown operator {op!r}")


# Checking what a rule asks for ------------------------------------------------------------------


def _need(ok: bool, expected: str) -> None:
    if not ok:
        raise RuleError("value", expected)


def checked_value(kind: str, value: Any, *, options: tuple[str, ...] = (),
                  currency: str | None = None) -> Any:  # fmt: skip
    """One value of a rule in the form it is stored; a RuleError says what was expected."""
    if options:
        _need(value in options, f"one of {', '.join(options)}")
        return value
    if kind == "boolean":
        _need(isinstance(value, bool), "true or false")
    elif kind in {"number", "percent"}:
        is_number = isinstance(value, int | float) and _number(value) is not None
        example = "a number (a percent as stored: 0.25 is 25%)" if kind == "percent" else "a number"
        _need(is_number and not isinstance(value, bool), example)
    elif kind == "money":
        if isinstance(value, int | float | str) and not isinstance(value, bool):
            _need(currency is not None, MONEY_EXAMPLE)
            value = {"amount": str(value), "currency": currency}
        return check_money(currency, None, None)(value)
    elif kind == "date":
        _need(_date(value) is not None and len(value) == 10, "a day such as 2026-12-31")
    elif kind == "datetime":
        is_day = isinstance(value, str) and len(value) == 10 and _date(value) is not None
        _need(is_day or has_offset(value),
              "a day such as 2026-12-31, or a time with its offset such as "
              "2026-12-31T09:00:00+01:00")  # fmt: skip
    else:
        _need(isinstance(value, str) and bool(value.strip()), "some text")
        _need(len(value) <= MAX_VALUE_CHARS, f"at most {MAX_VALUE_CHARS} characters")
    return value


__all__ = [
    "CHANGE_OPS",
    "ITEM_CHANGE_FIELDS",
    "MANY_VALUES",
    "MAX_VALUES",
    "MAX_VALUE_CHARS",
    "OPERATORS",
    "RECORD_FIELD_PREFIX",
    "RULE_FIELDS",
    "VALUELESS",
    "WHO_KINDS",
    "RuleField",
    "checked_value",
    "compare",
    "kind_of",
    "member_of",
    "readers",
    "record_rule_field",
]
