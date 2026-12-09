"""Review fixes for type definitions: reserved names, strict parsing, patterns, number keys."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef, check_schema, normalize_key


def _type(*fields: FieldDef, **extra: Any) -> RecordTypeDef:
    return RecordTypeDef(name="T", purpose="p", fields=tuple(fields), **extra)


@pytest.mark.parametrize(
    "name",
    [
        *("id", "archived", "created_at", "updated_at", "text_clipped", "related"),
        *("referenced_by", "model_config", "json"),
    ],
)
def test_names_the_record_view_uses_cannot_be_field_names(name: str) -> None:
    # They fit the name pattern, so the error says they are reserved, not malformed.
    (error,) = check_schema(_type(FieldDef(name, FieldKind.TEXT)))
    assert (error.rule, error.received) == ("reserved_name", name)


def _definition(**field_changes: Any) -> dict[str, Any]:
    return {
        "name": "T",
        "purpose": "p",
        "fields": [{"name": "a", "kind": "text", **field_changes}],
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"minimum": "5"},
        {"maximum": True},
        {"max_length": "x"},
        {"min_items": 1.5},
        {"required": "false"},
        {"long": "yes"},
        {"options": "abc"},
        {"pattern": 5},
        {"description": 5},
        {"name": 7},
        {"kind": "nonsense"},
    ],
    ids=lambda c: next(iter(c)),
)
def test_from_json_refuses_attributes_of_the_wrong_type(changes: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        RecordTypeDef.from_json(_definition(**changes))


@pytest.mark.parametrize(
    "broken",
    [
        {"mode": "strict"},
        {"summary_fields": "title"},
        {"key_fields": [1]},
        {"purpose": 5},
        {"fields": "none"},
        {"fields": [5]},
    ],
    ids=lambda c: next(iter(c)),
)
def test_from_json_refuses_a_malformed_type(broken: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        RecordTypeDef.from_json({**_definition(), **broken})


def test_from_json_still_accepts_a_valid_definition() -> None:
    parsed = RecordTypeDef.from_json(_definition(required=True, max_length=10, options=["a"]))
    assert parsed.fields[0].required is True and parsed.fields[0].max_length == 10


def test_a_pattern_python_cannot_compile_does_not_crash_the_default_check() -> None:
    field = FieldDef("t", FieldKind.TEXT, pattern=r"\p{L}+", default="abc")
    assert check_schema(_type(field)) == []


def _number_key() -> RecordTypeDef:
    return _type(FieldDef("k", FieldKind.NUMBER, required=True), key_fields=("k",))


def test_number_keys_compare_by_value_not_by_spelling() -> None:
    assert normalize_key(_number_key(), {"k": 1}) == normalize_key(_number_key(), {"k": 1.0})
    assert normalize_key(_number_key(), {"k": 1.5}) != normalize_key(_number_key(), {"k": 1})


def test_a_number_and_a_string_never_share_a_key() -> None:
    assert normalize_key(_number_key(), {"k": 5}) != normalize_key(_number_key(), {"k": "5"})
    assert normalize_key(_number_key(), {"k": True}) != normalize_key(_number_key(), {"k": 1})
