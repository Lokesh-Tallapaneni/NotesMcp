"""Compile a record type into a Pydantic model and map its errors into one error shape."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainValidator,
    StrictBool,
    create_model,
)
from pydantic import ValidationError as PydanticValidationError

from notesmcp.core.errors import RecordValidationError
from notesmcp.core.records import MISSING, FieldDef, FieldKind, RecordError, RecordTypeDef

_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_CLIP_CHARS = 200


class _RuleError(ValueError):
    """A failed check that names its rule, so error mapping needs no message parsing."""

    def __init__(self, rule: str, expected: Any) -> None:
        super().__init__(rule)
        self.rule = rule
        self.expected = expected


@dataclass(slots=True, frozen=True)
class RecordResult:
    """A record's values and its errors.

    Valid values come back normalized; invalid ones as given. Either way defaults fill the
    fields left out and nulls are dropped, so a report-mode record keeps its defaults.
    """

    values: dict[str, Any]
    errors: tuple[RecordError, ...]


def _number_check(field: FieldDef) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number or (isinstance(value, float) and not math.isfinite(value)):
            raise _RuleError("type", "number")
        if field.minimum is not None and value < field.minimum:
            raise _RuleError("minimum", field.minimum)
        if field.maximum is not None and value > field.maximum:
            raise _RuleError("maximum", field.maximum)
        return value

    return check


def _date_check(value: Any) -> Any:
    if isinstance(value, str) and _ISO_DAY.fullmatch(value):
        try:
            date.fromisoformat(value)
        except ValueError:
            pass
        else:
            return value
    raise _RuleError("type", "date")


def _enum_check(options: tuple[str, ...]) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        if isinstance(value, str) and value in options:
            return value
        raise _RuleError("one_of", options)

    return check


def _sized_list(item: Any, field: FieldDef) -> Any:
    return Annotated[list[item], Field(min_length=field.min_items, max_length=field.max_items)]


def _annotation(field: FieldDef) -> Any:
    kind = field.kind
    if kind is FieldKind.TEXT:
        return Annotated[
            str,
            Field(min_length=field.min_length, max_length=field.max_length, pattern=field.pattern),
        ]
    if kind is FieldKind.NUMBER:
        return Annotated[Any, PlainValidator(_number_check(field))]
    if kind is FieldKind.BOOLEAN:
        return StrictBool
    if kind is FieldKind.DATE:
        return Annotated[Any, PlainValidator(_date_check)]
    if kind is FieldKind.ENUM:
        return Annotated[Any, PlainValidator(_enum_check(field.options))]
    if kind is FieldKind.REFERENCE:
        record_id = Annotated[str, Field(min_length=1)]
        return _sized_list(record_id, field) if field.many else record_id
    if kind is FieldKind.LIST:
        assert field.item is not None
        return _sized_list(_annotation(field.item), field)
    return _object_model(field)


def _definitions(fields: tuple[FieldDef, ...]) -> dict[str, Any]:
    definitions: dict[str, Any] = {}
    for field in fields:
        annotation = _annotation(field)
        if field.required:
            definitions[field.name] = (
                annotation,
                ... if field.default is MISSING else field.default,
            )
        else:
            default = None if field.default is MISSING else field.default
            definitions[field.name] = (annotation | None, default)
    return definitions


def _object_model(field: FieldDef) -> type[BaseModel]:
    return create_model(
        f"Record_{field.name}",
        __config__=ConfigDict(extra="forbid"),
        **_definitions(field.fields),
    )


def _pattern_errors(fields: tuple[FieldDef, ...], prefix: str) -> list[RecordError]:
    errors: list[RecordError] = []
    for field in fields:
        path = f"{prefix}.{field.name}" if prefix else field.name
        if field.kind is FieldKind.TEXT and field.pattern is not None:
            try:
                probe = Annotated[str, Field(pattern=field.pattern)]
                create_model("PatternProbe", value=(probe, ...))
            except Exception:  # pydantic-core's SchemaError is not exported by pydantic
                errors.append(
                    RecordError(
                        path, "invalid_pattern", "a pattern without lookaround", field.pattern
                    )
                )
        errors.extend(_pattern_errors(field.fields, path))
        if field.item is not None:
            errors.extend(_pattern_errors((field.item,), f"{path}[]"))
    return errors


def compile_record_model(type_def: RecordTypeDef) -> type[BaseModel]:
    """Build the Pydantic model that validates records of this type."""
    problems = _pattern_errors(type_def.fields, "")
    if problems:
        raise RecordValidationError([p.as_dict() for p in problems])
    return create_model(
        f"Record_{type_def.name}",
        __config__=ConfigDict(extra="forbid"),
        **_definitions(type_def.fields),
    )


def _path(loc: tuple[int | str, ...]) -> str:
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}" if path else part
    return path


def _fields_at(type_def: RecordTypeDef, loc: tuple[int | str, ...]) -> tuple[FieldDef, ...]:
    fields = type_def.fields
    for part in loc:
        match = next((f for f in fields if f.name == part), None) if isinstance(part, str) else None
        fields = match.fields if match is not None else ()
    return fields


def _field_at(type_def: RecordTypeDef, loc: tuple[int | str, ...]) -> FieldDef | None:
    fields = type_def.fields
    current: FieldDef | None = None
    for part in loc:
        if isinstance(part, int):
            if current is not None and current.kind is FieldKind.LIST:
                current = current.item
            continue
        current = next((f for f in fields if f.name == part), None)
        if current is None:
            return None
        fields = current.fields
    return current


def _received(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= _CLIP_CHARS else f"{value[:_CLIP_CHARS]}…"
    if isinstance(value, list):
        return f"list of {len(value)} items"
    if isinstance(value, dict):
        return f"object with {len(value)} fields"
    return value


def _map_error(type_def: RecordTypeDef, error: Mapping[str, Any]) -> RecordError:
    loc = error["loc"]
    kind = error["type"]
    ctx = error.get("ctx") or {}
    path = _path(loc)
    field = _field_at(type_def, loc)
    received = _received(error.get("input"))
    if kind == "missing":
        return RecordError(path, "required", "a value", None)
    if kind == "extra_forbidden":
        names = tuple(f.name for f in _fields_at(type_def, loc[:-1]))
        return RecordError(path, "unknown_field", "a field of this type", received, names)
    raised = ctx.get("error") if kind == "value_error" else None
    if isinstance(raised, _RuleError):
        if raised.rule == "one_of":
            return RecordError(
                path, "one_of", "one of the options", received, tuple(raised.expected)
            )
        return RecordError(path, raised.rule, raised.expected, received)
    simple = {
        "minimum": ("minimum", "limit"),
        "maximum": ("maximum", "limit"),
        "string_too_short": ("min_length", "min_length"),
        "string_too_long": ("max_length", "max_length"),
        "string_pattern_mismatch": ("pattern", "pattern"),
        "too_short": ("min_items", "min_length"),
        "too_long": ("max_items", "max_length"),
    }
    if kind in simple:
        rule, key = simple[kind]
        return RecordError(path, rule, ctx.get(key), received)
    expected = field.kind.value if field is not None else "a valid value"
    return RecordError(path, "type", expected, received)


def _with_defaults(type_def: RecordTypeDef, values: Mapping[str, Any]) -> dict[str, Any]:
    """``values`` as given, without nulls, plus the default of each field left out."""
    given = {name: value for name, value in values.items() if value is not None}
    defaults = {
        f.name: f.default
        for f in type_def.fields
        if f.default is not MISSING and f.default is not None and f.name not in given
    }
    return {**given, **defaults}


def validate_record(
    type_def: RecordTypeDef,
    values: Mapping[str, Any],
    *,
    model: type[BaseModel] | None = None,
) -> RecordResult:
    """Validate ``values`` against the type; returns normalized values or every error found."""
    compiled = model if model is not None else compile_record_model(type_def)
    try:
        instance = compiled.model_validate(dict(values))
    except PydanticValidationError as exc:
        errors = tuple(_map_error(type_def, e) for e in exc.errors(include_url=False))
        return RecordResult(values=_with_defaults(type_def, values), errors=errors)
    return RecordResult(values=instance.model_dump(exclude_none=True), errors=())
