"""Compile a record type into a Pydantic model and map its errors into one error shape."""

from __future__ import annotations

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
from notesmcp.core.record_values import (
    RuleError,
    check_datetime,
    check_email,
    check_money,
    check_number,
    check_url,
    has_offset,
)
from notesmcp.core.records import MISSING, FieldDef, FieldKind, RecordError, RecordTypeDef

_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_CLIP_CHARS = 200


@dataclass(slots=True, frozen=True)
class RecordResult:
    """A record's values and its errors.

    Valid values come back normalized; invalid ones as given. Either way defaults fill the
    fields left out and nulls are dropped, so a report-mode record keeps its defaults.
    """

    values: dict[str, Any]
    errors: tuple[RecordError, ...]


def is_iso_day(value: Any) -> bool:
    """Whether ``value`` is a day written ``YYYY-MM-DD``, the one form a date field holds."""
    if not (isinstance(value, str) and _ISO_DAY.fullmatch(value)):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _date_check(value: Any) -> Any:
    if is_iso_day(value):
        return value
    raise RuleError("type", "date")


def _enum_check(options: tuple[str, ...]) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        if isinstance(value, str) and value in options:
            return value
        raise RuleError("one_of", options)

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
    if kind in (FieldKind.NUMBER, FieldKind.PERCENT):
        return Annotated[Any, PlainValidator(check_number(field.minimum, field.maximum))]
    if kind is FieldKind.DATETIME:
        return Annotated[Any, PlainValidator(check_datetime)]
    if kind is FieldKind.URL:
        return Annotated[Any, PlainValidator(check_url)]
    if kind is FieldKind.EMAIL:
        return Annotated[Any, PlainValidator(check_email)]
    if kind is FieldKind.MONEY:
        check = check_money(field.currency, field.minimum, field.maximum)
        return Annotated[Any, PlainValidator(check)]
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
    if isinstance(raised, RuleError):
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


def with_defaults(fields: tuple[FieldDef, ...], values: Mapping[str, Any]) -> dict[str, Any]:
    """``values`` as a valid save stores them: nulls dropped, each left-out field's default added,
    nested objects (and objects in lists) filled the same way, so a rule problem changes nothing
    but the errors it reports."""
    by_name = {f.name: f for f in fields}
    out: dict[str, Any] = {}
    for name, value in values.items():
        if value is not None:
            out[name] = _filled(by_name.get(name), value)
    for f in fields:
        if f.name not in values and f.default is not MISSING and f.default is not None:
            out[f.name] = f.default
    return out


def _filled(field: FieldDef | None, value: Any) -> Any:
    if field is None:
        return value
    if field.kind is FieldKind.OBJECT and isinstance(value, Mapping):
        return with_defaults(field.fields, value)
    if field.kind is FieldKind.LIST and field.item is not None and isinstance(value, list):
        return [_filled(field.item, v) for v in value]
    return value


def split_hidden(
    fields: tuple[FieldDef, ...], values: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """``values`` as (shown, hidden): hidden is what a removed field left behind, in a group too."""
    by_name = {f.name: f for f in fields}
    shown: dict[str, Any] = {}
    hidden: dict[str, Any] = {}
    for name, value in values.items():
        field = by_name.get(name)
        if field is None:
            hidden[name] = value
        elif field.kind is FieldKind.OBJECT and isinstance(value, Mapping):
            shown[name], inner = split_hidden(field.fields, value)
            if inner:
                hidden[name] = inner
        else:
            shown[name] = value
    return shown, hidden


def with_hidden(
    fields: tuple[FieldDef, ...], values: Mapping[str, Any], hidden: Mapping[str, Any]
) -> dict[str, Any]:
    """``values`` with what :func:`split_hidden` set aside put back; a cleared group
    drops its own."""
    groups = {f.name: f.fields for f in fields}
    out = dict(values)
    for name, value in hidden.items():
        if name not in groups:
            out[name] = value
        elif isinstance(out.get(name), Mapping):
            out[name] = with_hidden(groups[name], out[name], value)
    return out


def without_hidden(
    fields: tuple[FieldDef, ...], values: Mapping[str, Any], gone: Mapping[str, Any]
) -> dict[str, Any]:
    """``values`` without the ones in ``gone``, a hidden part of :func:`split_hidden`."""
    groups = {f.name: f.fields for f in fields}
    out = {name: value for name, value in values.items() if name in groups or name not in gone}
    for name in gone.keys() & groups.keys():
        out[name] = without_hidden(groups[name], out[name], gone[name])
    return out


def hidden_paths(fields: tuple[FieldDef, ...], hidden: Mapping[str, Any]) -> list[str]:
    """The dotted name of each field in a hidden part ("pay.high")."""
    groups = {f.name: f.fields for f in fields}
    paths: list[str] = []
    for name, value in hidden.items():
        if name in groups:
            paths.extend(f"{name}.{inner}" for inner in hidden_paths(groups[name], value))
        else:
            paths.append(name)
    return paths


def resolve_datetimes(
    fields: tuple[FieldDef, ...],
    values: Mapping[str, Any],
    resolve: Callable[[str], str],
    prefix: str = "",
) -> tuple[dict[str, Any], list[RecordError]]:
    """``values`` with each datetime written without an offset (or in words) passed through
    ``resolve``, and an error for each one it refused; nested objects and lists included."""
    out = dict(values)
    errors: list[RecordError] = []
    for field in fields:
        if field.name not in values:
            continue
        path = f"{prefix}.{field.name}" if prefix else field.name
        out[field.name] = _resolved(field, values[field.name], resolve, path, errors)
    return out, errors


def _resolved(
    field: FieldDef, value: Any, resolve: Callable[[str], str], path: str, errors: list[RecordError]
) -> Any:
    if field.kind is FieldKind.DATETIME and isinstance(value, str) and not has_offset(value):
        try:
            return resolve(value)
        except RuleError as e:
            errors.append(RecordError(path, e.rule, e.expected, value))
            return value
    if field.kind is FieldKind.OBJECT and isinstance(value, Mapping):
        nested, problems = resolve_datetimes(field.fields, value, resolve, path)
        errors.extend(problems)
        return nested
    if field.kind is FieldKind.LIST and field.item is not None and isinstance(value, list):
        return [
            _resolved(field.item, v, resolve, f"{path}[{i}]", errors) for i, v in enumerate(value)
        ]
    return value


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
        return RecordResult(values=with_defaults(type_def.fields, values), errors=errors)
    return RecordResult(values=instance.model_dump(exclude_none=True), errors=())
