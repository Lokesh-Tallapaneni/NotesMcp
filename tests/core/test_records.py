"""Record type definitions: JSON round trip, schema-save checks and unique-key normalization."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from notesmcp.core import limits
from notesmcp.core.records import (
    MAX_SHOWN_FIELDS,
    MISSING,
    FieldDef,
    FieldKind,
    RecordError,
    RecordTypeDef,
    check_schema,
    normalize_key,
)
from tests.records_shapes import all_shapes, job_types, meeting_type


def _type(*fields: FieldDef, **extra: Any) -> RecordTypeDef:
    return RecordTypeDef(name="T", purpose="p", fields=tuple(fields), **extra)


def _rules(type_def: RecordTypeDef) -> set[str]:
    return {error.rule for error in check_schema(type_def)}


@pytest.mark.parametrize("type_def", all_shapes(), ids=lambda t: t.name)
def test_from_json_round_trips_every_shape(type_def: RecordTypeDef) -> None:
    assert RecordTypeDef.from_json(type_def.to_json()) == type_def


@pytest.mark.parametrize("type_def", all_shapes(), ids=lambda t: t.name)
def test_check_schema_accepts_the_three_shapes(type_def: RecordTypeDef) -> None:
    assert check_schema(type_def) == []


def test_a_field_without_a_default_serializes_without_one() -> None:
    plain = FieldDef("a", FieldKind.TEXT)
    assert plain.default is MISSING
    assert "default" not in plain.to_json()


def test_check_schema_rejects_duplicate_field_names() -> None:
    dup = _type(FieldDef("a", FieldKind.TEXT), FieldDef("a", FieldKind.NUMBER))
    assert "duplicate_field" in _rules(dup)


def test_check_schema_rejects_an_enum_without_options() -> None:
    assert "options_required" in _rules(_type(FieldDef("s", FieldKind.ENUM)))


def test_check_schema_rejects_a_default_outside_its_own_constraint() -> None:
    bad = _type(FieldDef("n", FieldKind.NUMBER, minimum=0, default=-1))
    assert "default_invalid" in _rules(bad)


def test_check_schema_rejects_a_default_that_is_not_an_enum_option() -> None:
    bad = _type(FieldDef("s", FieldKind.ENUM, options=("a", "b"), default="c"))
    assert "default_invalid" in _rules(bad)


def test_check_schema_rejects_summary_fields_that_do_not_exist() -> None:
    bad = _type(FieldDef("a", FieldKind.TEXT), summary_fields=("nope",))
    assert "unknown_summary_field" in _rules(bad)


@pytest.mark.parametrize(
    "summary",
    [
        FieldDef("x", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT)),
        FieldDef("x", FieldKind.OBJECT, fields=(FieldDef("y", FieldKind.TEXT),)),
        FieldDef("x", FieldKind.TEXT, long=True),
    ],
    ids=["list", "object", "long text"],
)
def test_check_schema_rejects_summary_fields_that_cannot_be_shown_in_a_row(
    summary: FieldDef,
) -> None:
    assert "invalid_summary_field" in _rules(_type(summary, summary_fields=("x",)))


@pytest.mark.parametrize(
    "key_field",
    [
        FieldDef("k", FieldKind.TEXT),
        FieldDef("k", FieldKind.LIST, required=True, item=FieldDef("item", FieldKind.TEXT)),
        FieldDef("k", FieldKind.REFERENCE, required=True, target_type="T", many=True),
        FieldDef("k", FieldKind.OBJECT, required=True, fields=(FieldDef("y", FieldKind.TEXT),)),
    ],
    ids=["not required", "list", "many reference", "object"],
)
def test_check_schema_rejects_unusable_key_fields(key_field: FieldDef) -> None:
    assert "invalid_key_field" in _rules(_type(key_field, key_fields=("k",)))


def test_check_schema_rejects_a_key_naming_a_missing_field() -> None:
    bad = _type(FieldDef("a", FieldKind.TEXT, required=True), key_fields=("zzz",))
    assert "unknown_key_field" in _rules(bad)


def test_check_schema_rejects_a_reference_inside_a_nested_value() -> None:
    nested = FieldDef(
        "o", FieldKind.OBJECT, fields=(FieldDef("r", FieldKind.REFERENCE, target_type="X"),)
    )
    assert "reference_in_object" in _rules(_type(nested))


def test_check_schema_rejects_a_reference_without_a_target_type() -> None:
    assert "target_required" in _rules(_type(FieldDef("r", FieldKind.REFERENCE)))


def test_check_schema_rejects_a_type_with_no_fields() -> None:
    assert "fields_required" in _rules(_type())


def test_a_row_summary_is_at_most_as_many_fields_as_a_row_shows() -> None:
    # A row of many long summary fields could alone pass the page cap, and then no page could
    # step over it.
    fields = [FieldDef(f"f{i}", FieldKind.TEXT) for i in range(MAX_SHOWN_FIELDS + 1)]
    names = tuple(f.name for f in fields)
    assert "too_many_summary_fields" in _rules(_type(*fields, summary_fields=names))
    assert "too_many_summary_fields" not in _rules(
        _type(*fields, summary_fields=names[:MAX_SHOWN_FIELDS])
    )


def test_check_schema_rejects_too_many_fields() -> None:
    many = [FieldDef(f"f{i}", FieldKind.TEXT) for i in range(limits.MAX_FIELDS_PER_TYPE + 1)]
    assert "too_many_fields" in _rules(_type(*many))


@pytest.mark.parametrize(
    "name",
    ["a.b", "x y", "A", "1x", "", "n" * 65, "abc\n"],
)
def test_check_schema_rejects_unsafe_field_names(name: str) -> None:
    assert "invalid_field_name" in _rules(_type(FieldDef(name, FieldKind.TEXT)))


def test_check_schema_returns_every_problem_not_just_the_first() -> None:
    bad = _type(FieldDef("a", FieldKind.ENUM), FieldDef("a", FieldKind.TEXT))
    assert {"options_required", "duplicate_field"} <= _rules(bad)


def test_normalize_key_ignores_case_and_edge_whitespace() -> None:
    company = job_types()["Company"]
    keys = {
        normalize_key(company, {"name": value})
        for value in ("  Google ", "google", "GOOGLE", "Google" + chr(0xA0))
    }
    assert len(keys) == 1 and None not in keys


def test_normalize_key_folds_unicode_case() -> None:
    company = job_types()["Company"]
    assert normalize_key(company, {"name": "Straße"}) == normalize_key(company, {"name": "STRASSE"})


def test_normalize_key_joins_several_fields_and_compares_references_by_id() -> None:
    job = job_types()["Job"]
    key = normalize_key(job, {"company": "01ABC", "title": "Backend Engineer"})
    assert key == "01ABC\x1fbackend engineer"


def test_normalize_key_is_none_when_a_key_field_is_missing_or_blank() -> None:
    job = job_types()["Job"]
    assert normalize_key(job, {"company": "01ABC"}) is None
    assert normalize_key(job, {"company": "01ABC", "title": "   "}) is None


def test_normalize_key_is_none_for_a_type_without_a_key() -> None:
    assert normalize_key(meeting_type(), {"title": "x", "held_on": "2026-12-01"}) is None


def test_record_error_as_dict_has_the_five_keys() -> None:
    error = RecordError(path="a", rule="required", expected="a value", received=None)
    assert set(error.as_dict()) == {"path", "rule", "expected", "received", "options"}
    assert replace(error, options=("x",)).as_dict()["options"] == ["x"]


def test_a_field_without_a_known_kind_names_the_kinds() -> None:
    with pytest.raises(ValueError, match="kind must be one of boolean"):
        RecordTypeDef.from_json({"name": "T", "fields": [{"name": "abc"}]})


def _shown(*fields: FieldDef, summary: tuple[str, ...] = ()) -> tuple[str, ...]:
    type_def = RecordTypeDef(name="T", purpose="p", fields=fields, summary_fields=summary)
    return type_def.shown_fields()


def test_shown_fields_are_the_declared_summary_fields() -> None:
    fields = (FieldDef("a", FieldKind.TEXT), FieldDef("b", FieldKind.NUMBER, required=True))
    assert _shown(*fields, summary=("b",)) == ("b",)


def test_without_summary_fields_a_row_shows_the_title_and_the_required_fields() -> None:
    fields = (
        FieldDef("bio", FieldKind.TEXT, long=True, required=True),
        FieldDef("tags", FieldKind.LIST, required=True, item=FieldDef("tag", FieldKind.TEXT)),
        FieldDef("name", FieldKind.TEXT),
        FieldDef("email", FieldKind.TEXT, required=True),
        FieldDef("age", FieldKind.NUMBER),
    )
    assert _shown(*fields) == ("name", "email")


def test_without_summary_fields_at_most_five_are_shown() -> None:
    fields = tuple(FieldDef(f"f{i}", FieldKind.NUMBER, required=True) for i in range(8))
    assert _shown(*fields) == ("f0", "f1", "f2", "f3", "f4")


def test_without_a_title_or_required_field_a_row_shows_the_first_short_fields() -> None:
    # Showing none would leave the rows as bare ids, the disagreement C-B2 was about.
    fields = (
        FieldDef("notes", FieldKind.TEXT, long=True),
        FieldDef("amount", FieldKind.NUMBER),
        FieldDef("paid_on", FieldKind.DATE),
    )
    assert _shown(*fields) == ("amount", "paid_on")


def test_a_type_of_lists_and_objects_only_shows_no_field() -> None:
    fields = (FieldDef("tags", FieldKind.LIST, item=FieldDef("tag", FieldKind.TEXT)),)
    assert _shown(*fields) == ()
