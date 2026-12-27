"""Record type definitions: typed fields, references, keys and the schema-save checks."""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, Field, TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from notesmcp.core import limits, record_values

MISSING: Final[object] = object()
KEY_SEPARATOR: Final[str] = "\x1f"

_NAME_PATTERN: Final[str] = r"^[a-z][a-z0-9_]{0,63}$"
_NAME_RE: Final[re.Pattern[str]] = re.compile(_NAME_PATTERN)
# Names the record view adds beside a record's own fields, so a field cannot shadow them.
_VIEW_NAMES: Final[frozenset[str]] = frozenset(
    {"id", "archived", "created_at", "updated_at", "text_clipped", "related", "referenced_by"}
)
_RESERVED_NAMES: Final[frozenset[str]] = frozenset(dir(BaseModel)) | _VIEW_NAMES


class FieldKind(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    ENUM = "enum"
    LIST = "list"
    OBJECT = "object"
    REFERENCE = "reference"
    DATETIME = "datetime"
    URL = "url"
    EMAIL = "email"
    MONEY = "money"
    PERCENT = "percent"


_KEY_KINDS: Final[frozenset[FieldKind]] = frozenset(
    {
        FieldKind.TEXT,
        FieldKind.NUMBER,
        FieldKind.DATE,
        FieldKind.ENUM,
        FieldKind.REFERENCE,
        FieldKind.DATETIME,
        FieldKind.URL,
        FieldKind.EMAIL,
    }
)
# Kinds stored as plain text, which text search and a contains filter read.
TEXT_KINDS: Final[frozenset[FieldKind]] = frozenset(
    {FieldKind.TEXT, FieldKind.URL, FieldKind.EMAIL}
)
# What a table offers to filter and sort on, per kind. find_records itself accepts a little more
# (any operator on a filterable kind), so an agent's existing calls keep working.
_ORDERED_KINDS: Final[frozenset[FieldKind]] = frozenset(
    {FieldKind.NUMBER, FieldKind.DATE, FieldKind.DATETIME, FieldKind.MONEY, FieldKind.PERCENT}
)
_EQUALITY_KINDS: Final[frozenset[FieldKind]] = frozenset(
    {FieldKind.BOOLEAN, FieldKind.ENUM, FieldKind.REFERENCE}
)
_SORTABLE_KINDS: Final[frozenset[FieldKind]] = (
    _ORDERED_KINDS | TEXT_KINDS | {FieldKind.BOOLEAN, FieldKind.ENUM}
)


def filter_operators(field: FieldDef) -> tuple[str, ...]:
    """The operators a filter on ``field`` is offered; none for a kind that cannot be filtered."""
    if field.kind is FieldKind.MONEY and field.currency is None:
        return ()
    if field.kind in TEXT_KINDS:
        return ("contains", "eq", "ne")
    if field.kind in _ORDERED_KINDS:
        return ("eq", "ne", "lt", "lte", "gt", "gte")
    if field.kind in _EQUALITY_KINDS:
        return ("eq", "ne")
    return ()


def is_sortable(field: FieldDef) -> bool:
    """Whether records can be ordered by ``field`` (a long text, a list or a reference cannot)."""
    if field.kind is FieldKind.TEXT and field.long:
        return False
    if field.kind is FieldKind.MONEY:
        return field.currency is not None
    return field.kind in _SORTABLE_KINDS


# Attributes that only mean something on one kind; anywhere else they are refused.
_KIND_ATTRIBUTES: Final[dict[str, FieldKind]] = {
    "currency": FieldKind.MONEY,
    "precision": FieldKind.PERCENT,
}

_NUMBER_KEYS: Final[frozenset[str]] = frozenset({"minimum", "maximum"})
_INTEGER_KEYS: Final[frozenset[str]] = frozenset(
    {"min_length", "max_length", "min_items", "max_items", "precision"}
)
_OPTIONAL_ATTRIBUTES: Final[tuple[str, ...]] = (
    "description",
    "minimum",
    "maximum",
    "min_length",
    "max_length",
    "pattern",
    "min_items",
    "max_items",
    "target_type",
    "currency",
    "precision",
)


def _need(ok: bool, key: str, expected: str) -> None:
    if not ok:
        raise ValueError(f"{key} must be {expected}")


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_texts(value: Any) -> bool:
    return isinstance(value, list | tuple) and all(isinstance(v, str) for v in value)


def _check_field_json(data: Any) -> None:
    _need(isinstance(data, Mapping), "a field", "an object")
    _need(isinstance(data.get("name"), str), "name", "text")
    kinds = sorted(kind.value for kind in FieldKind)
    _need(data.get("kind") in kinds, "kind", f"one of {', '.join(kinds)}")
    for key in ("required", "long", "many"):
        _need(key not in data or isinstance(data[key], bool), key, "true or false")
    for key in _OPTIONAL_ATTRIBUTES:
        if key not in data:
            continue
        if key in _NUMBER_KEYS:
            _need(_is_number(data[key]), key, "a number")
        elif key in _INTEGER_KEYS:
            _need(_is_int(data[key]), key, "a whole number")
        else:
            _need(isinstance(data[key], str), key, "text")
    _need("options" not in data or _is_texts(data["options"]), "options", "a list of text")
    _need("item" not in data or isinstance(data["item"], Mapping), "item", "an object")
    _need("fields" not in data or isinstance(data["fields"], list), "fields", "a list")


@dataclass(slots=True, frozen=True)
class RecordError:
    """One validation problem, in the shape every surface returns."""

    path: str
    rule: str
    expected: Any
    received: Any
    options: tuple[Any, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "rule": self.rule,
            "expected": self.expected,
            "received": self.received,
            "options": list(self.options),
        }


@dataclass(slots=True, frozen=True)
class FieldDef:
    """One field of a record type."""

    name: str
    kind: FieldKind
    required: bool = False
    default: Any = MISSING
    description: str = ""
    long: bool = False
    minimum: float | None = None
    maximum: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    pattern: str | None = None
    min_items: int | None = None
    max_items: int | None = None
    options: tuple[str, ...] = ()
    item: FieldDef | None = None
    fields: tuple[FieldDef, ...] = ()
    target_type: str | None = None
    many: bool = False
    # money: the one ISO 4217 currency this field holds; None lets each record name its own.
    currency: str | None = None
    # percent: how many decimals to show (0-4).
    precision: int | None = None

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"name": self.name, "kind": self.kind.value}
        if self.required:
            data["required"] = True
        if self.default is not MISSING:
            data["default"] = self.default
        if self.long:
            data["long"] = True
        if self.many:
            data["many"] = True
        for attribute in _OPTIONAL_ATTRIBUTES:
            value = getattr(self, attribute)
            if value not in (None, ""):
                data[attribute] = value
        if self.options:
            data["options"] = list(self.options)
        if self.item is not None:
            data["item"] = self.item.to_json()
        if self.fields:
            data["fields"] = [child.to_json() for child in self.fields]
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any], depth: int = 1) -> FieldDef:
        _need(
            depth <= limits.MAX_FIELD_DEPTH,
            "fields",
            f"nested at most {limits.MAX_FIELD_DEPTH} levels deep",
        )
        _check_field_json(data)
        values: dict[str, Any] = {
            "name": data["name"],
            "kind": FieldKind(data["kind"]),
            "required": bool(data.get("required", False)),
            "long": bool(data.get("long", False)),
            "many": bool(data.get("many", False)),
            "options": tuple(data.get("options", ())),
            "fields": tuple(cls.from_json(child, depth + 1) for child in data.get("fields", ())),
        }
        if "default" in data:
            values["default"] = data["default"]
        if "item" in data:
            values["item"] = cls.from_json(data["item"], depth + 1)
        for attribute in _OPTIONAL_ATTRIBUTES:
            if attribute in data:
                values[attribute] = data[attribute]
        return cls(**values)


# A type without declared summary fields shows at most this many in its compact rows (REC-05a).
MAX_SHOWN_FIELDS = 5


def is_summary_kind(field: FieldDef) -> bool:
    """Whether ``field`` fits in a compact row: a scalar or reference, not long text."""
    return field.kind not in (FieldKind.LIST, FieldKind.OBJECT) and not (
        field.kind is FieldKind.TEXT and field.long
    )


@dataclass(slots=True, frozen=True)
class RecordTypeDef:
    """A named record type: its fields, summary fields, unique key and enforcement mode."""

    name: str
    purpose: str
    fields: tuple[FieldDef, ...]
    summary_fields: tuple[str, ...] = ()
    key_fields: tuple[str, ...] = ()
    mode: Literal["report", "enforce"] = "report"

    def field(self, name: str) -> FieldDef | None:
        return next((f for f in self.fields if f.name == name), None)

    def shown_fields(self) -> tuple[str, ...]:
        """The fields a compact row shows: the declared summary fields, or with none declared
        the title field (the first short text field) plus the required fields, capped at 5;
        with neither, the first short fields, so a row is never a bare id while one exists."""
        if self.summary_fields:
            return self.summary_fields
        title = next((f.name for f in self.fields if f.kind is FieldKind.TEXT and not f.long), None)
        names = [title] if title is not None else []
        required = [f for f in self.fields if f.required and is_summary_kind(f)]
        names += [f.name for f in required if f.name != title]
        if not names:
            names = [f.name for f in self.fields if is_summary_kind(f)]
        return tuple(names[:MAX_SHOWN_FIELDS])

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "purpose": self.purpose,
            "fields": [f.to_json() for f in self.fields],
            "summary_fields": list(self.summary_fields),
            "key_fields": list(self.key_fields),
            "mode": self.mode,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> RecordTypeDef:
        _need(isinstance(data, Mapping), "a record type", "an object")
        _need(isinstance(data.get("name"), str), "name", "text")
        _need(isinstance(data.get("purpose", ""), str), "purpose", "text")
        _need(isinstance(data.get("fields"), list), "fields", "a list")
        for key in ("summary_fields", "key_fields"):
            _need(_is_texts(data.get(key, [])), key, "a list of text")
        _need(data.get("mode", "report") in ("report", "enforce"), "mode", "report or enforce")
        return cls(
            name=data["name"],
            purpose=data.get("purpose", ""),
            fields=tuple(FieldDef.from_json(f) for f in data["fields"]),
            summary_fields=tuple(data.get("summary_fields", ())),
            key_fields=tuple(data.get("key_fields", ())),
            mode=data.get("mode", "report"),
        )


def _error(path: str, rule: str, expected: Any, received: Any) -> RecordError:
    return RecordError(path=path, rule=rule, expected=expected, received=received)


def _contains_reference(field: FieldDef) -> bool:
    if field.kind is FieldKind.REFERENCE:
        return True
    if field.item is not None and _contains_reference(field.item):
        return True
    return any(_contains_reference(child) for child in field.fields)


@functools.lru_cache(maxsize=256)
def _pattern_adapter(pattern: str) -> TypeAdapter[str] | None:
    """A validator for ``pattern`` on pydantic-core's linear-time engine, the one records use;
    None for a pattern it cannot run (compile_record_model reports that one)."""
    try:
        return TypeAdapter(Annotated[str, Field(pattern=pattern)])
    except Exception:  # pydantic-core's SchemaError is not exported by pydantic
        return None


def _no_match(pattern: str, value: str) -> bool:
    """Whether ``value`` misses ``pattern``, judged as a record's value would be.

    Never Python's backtracking ``re``: a pattern like ``(a+)+$`` against a long default would
    hold the event loop for hours.
    """
    adapter = _pattern_adapter(pattern)
    if adapter is None:
        return False
    try:
        adapter.validate_python(value)
    except PydanticValidationError:
        return True
    return False


def _default_problem(field: FieldDef) -> str | None:
    value = field.default
    if value is MISSING:
        return None
    kind = field.kind
    if kind is FieldKind.TEXT:
        if not isinstance(value, str):
            return "a text value"
        if field.min_length is not None and len(value) < field.min_length:
            return f"at least {field.min_length} characters"
        if field.max_length is not None and len(value) > field.max_length:
            return f"at most {field.max_length} characters"
        if field.pattern is not None and _no_match(field.pattern, value):
            return f"text matching {field.pattern}"
    elif kind is FieldKind.NUMBER:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return "a number"
        if field.minimum is not None and value < field.minimum:
            return f"at least {field.minimum}"
        if field.maximum is not None and value > field.maximum:
            return f"at most {field.maximum}"
    elif kind is FieldKind.BOOLEAN:
        return None if isinstance(value, bool) else "true or false"
    elif kind is FieldKind.DATE:
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            return "a date as YYYY-MM-DD"
    elif kind is FieldKind.ENUM:
        return None if value in field.options else f"one of {', '.join(field.options)}"
    elif kind is FieldKind.LIST:
        if not isinstance(value, list):
            return "a list"
        if field.min_items is not None and len(value) < field.min_items:
            return f"at least {field.min_items} items"
        if field.max_items is not None and len(value) > field.max_items:
            return f"at most {field.max_items} items"
    elif kind is FieldKind.OBJECT:
        return None if isinstance(value, dict) else "an object"
    elif kind is FieldKind.REFERENCE:
        return "no default (a reference cannot have one)"
    else:
        return _value_problem(field, value)
    return None


def _value_problem(field: FieldDef, value: Any) -> str | None:
    """What a datetime, url, email, money or percent default should have been, or None."""
    checks: dict[FieldKind, Any] = {
        FieldKind.DATETIME: record_values.check_datetime,
        FieldKind.URL: record_values.check_url,
        FieldKind.EMAIL: record_values.check_email,
        FieldKind.MONEY: record_values.check_money(field.currency, field.minimum, field.maximum),
        FieldKind.PERCENT: record_values.check_number(field.minimum, field.maximum),
    }
    try:
        checks[field.kind](value)
    except record_values.RuleError as e:
        return str(e.expected)
    return None


def _check_name(name: str, path: str, errors: list[RecordError]) -> None:
    if not _NAME_RE.fullmatch(name):
        errors.append(_error(path, "invalid_field_name", _NAME_PATTERN, name))
    elif name in _RESERVED_NAMES:
        errors.append(_error(path, "reserved_name", "a name records do not use themselves", name))


def _check_field(field: FieldDef, path: str, errors: list[RecordError]) -> None:
    _check_name(field.name, path, errors)
    kind = field.kind
    if kind is FieldKind.ENUM and not field.options:
        errors.append(_error(path, "options_required", "at least one option", None))
    if kind is FieldKind.REFERENCE and not field.target_type:
        errors.append(_error(path, "target_required", "a target record type", None))
    for attribute, owner in _KIND_ATTRIBUTES.items():
        if getattr(field, attribute) is not None and kind is not owner:
            errors.append(_error(path, "invalid_attribute", f"{attribute} only on {owner}", kind))
    if field.currency is not None and field.currency not in record_values.CURRENCIES:
        errors.append(_error(path, "currency", record_values.CURRENCY_EXAMPLE, field.currency))
    if field.precision is not None and not 0 <= field.precision <= record_values.MAX_PRECISION:
        errors.append(
            _error(path, "precision", f"0 to {record_values.MAX_PRECISION}", field.precision)
        )
    if kind is FieldKind.LIST:
        if field.item is None:
            errors.append(_error(path, "item_required", "an item definition", None))
        elif field.item.kind in (FieldKind.LIST, FieldKind.OBJECT):
            errors.append(_error(path, "invalid_item_kind", "a scalar item", field.item.kind.value))
        else:
            _check_field(field.item, f"{path}[]", errors)
    if kind is FieldKind.OBJECT:
        _check_fields(field.fields, path, errors)
        if any(_contains_reference(child) for child in field.fields):
            errors.append(_error(path, "reference_in_object", "no references", "a reference"))
    problem = _default_problem(field)
    if problem is not None:
        errors.append(_error(path, "default_invalid", problem, field.default))


def _check_fields(fields: tuple[FieldDef, ...], prefix: str, errors: list[RecordError]) -> None:
    if not fields:
        errors.append(_error(prefix or "fields", "fields_required", "at least one field", None))
    seen: set[str] = set()
    for field in fields:
        path = f"{prefix}.{field.name}" if prefix else field.name
        if field.name in seen:
            errors.append(_error(path, "duplicate_field", "a unique name", field.name))
        seen.add(field.name)
        _check_field(field, path, errors)


def check_schema(type_def: RecordTypeDef) -> list[RecordError]:
    """Every problem that stops this definition from being saved; empty when it is valid."""
    errors: list[RecordError] = []
    _check_fields(type_def.fields, "", errors)
    if len(type_def.fields) > limits.MAX_FIELDS_PER_TYPE:
        errors.append(
            _error("fields", "too_many_fields", limits.MAX_FIELDS_PER_TYPE, len(type_def.fields))
        )
    if len(type_def.summary_fields) > MAX_SHOWN_FIELDS:
        # A row is a summary: with more fields one row alone could outgrow a page.
        errors.append(
            _error(
                "summary_fields",
                "too_many_summary_fields",
                MAX_SHOWN_FIELDS,
                len(type_def.summary_fields),
            )
        )
    for name in type_def.summary_fields:
        field = type_def.field(name)
        if field is None:
            errors.append(_error(name, "unknown_summary_field", "a field of this type", name))
        elif not is_summary_kind(field):
            errors.append(_error(name, "invalid_summary_field", "a short scalar field", name))
    for name in type_def.key_fields:
        field = type_def.field(name)
        if field is None:
            errors.append(_error(name, "unknown_key_field", "a field of this type", name))
        elif not field.required or field.kind not in _KEY_KINDS or field.many:
            errors.append(_error(name, "invalid_key_field", "a required scalar field", name))
    return errors


def _normalize_part(field: FieldDef | None, value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return f"b:{value}"
    if isinstance(value, int | float):
        number = float(value)
        return f"n:{int(number)}" if number.is_integer() else f"n:{number!r}"
    if isinstance(value, str):
        text = unicodedata.normalize("NFKC", value).strip()
        if not text:
            return None
        text = text.replace("%", "%25").replace(KEY_SEPARATOR, "%1F")
        # A reference id and a web address's path keep their case.
        exact = field is not None and field.kind in (FieldKind.REFERENCE, FieldKind.URL)
        return text if exact else text.casefold()
    return repr(value)


def normalize_key(type_def: RecordTypeDef, values: Mapping[str, Any]) -> str | None:
    """The stored unique key, or ``None`` when the type has no key or a key part is blank."""
    if not type_def.key_fields:
        return None
    parts: list[str] = []
    for name in type_def.key_fields:
        part = _normalize_part(type_def.field(name), values.get(name))
        if part is None:
            return None
        parts.append(part)
    return KEY_SEPARATOR.join(parts)


def record_title(
    definition: RecordTypeDef | None, data: Mapping[str, Any], *, clip: int = 200
) -> str | None:
    """The first summary field that has text (clipped), or None: how a record is named."""
    for name in definition.shown_fields() if definition else ():
        value = data.get(name)
        if isinstance(value, str) and value:
            return value[:clip]
    return None


def reference_ids(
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
