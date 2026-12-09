"""Compiling a record type into a Pydantic model and mapping its errors to our shape."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.errors import RecordValidationError, ValidationError
from notesmcp.core.record_model import compile_record_model, validate_record
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from tests.records_shapes import STATUSES, book_types, job_types, meeting_type

JOB = job_types()["Job"]
VALID_JOB: dict[str, Any] = {"title": "Backend Engineer", "company": "01COMPANY"}


def _type(*fields: FieldDef) -> RecordTypeDef:
    return RecordTypeDef(name="T", purpose="p", fields=tuple(fields), mode="enforce")


def _one(type_def: RecordTypeDef, values: dict[str, Any]) -> Any:
    errors = validate_record(type_def, values).errors
    assert len(errors) == 1, errors
    return errors[0]


def test_valid_job_returns_values_with_defaults_applied() -> None:
    result = validate_record(JOB, VALID_JOB)
    assert result.errors == ()
    assert result.values["status"] == "applied"
    assert result.values["title"] == "Backend Engineer"


def test_an_invalid_record_keeps_its_values_with_defaults_applied() -> None:
    # Report mode stores a record with violations; it must still get its defaults.
    result = validate_record(JOB, {"title": "Backend Engineer", "salary": None, "company": 5})
    assert [e.path for e in result.errors] == ["company"]
    assert result.values == {"title": "Backend Engineer", "company": 5, "status": "applied"}


def test_optional_fields_left_out_or_null_are_not_stored() -> None:
    result = validate_record(JOB, {**VALID_JOB, "applied_on": None})
    assert "applied_on" not in result.values and "salary" not in result.values


def test_unknown_field_is_rejected_with_rule_unknown_field() -> None:
    error = _one(JOB, {**VALID_JOB, "colour": "red"})
    assert (error.path, error.rule, error.received) == ("colour", "unknown_field", "red")
    assert "title" in error.options


def test_missing_required_field_reports_rule_required_and_path() -> None:
    error = _one(JOB, {"company": "01COMPANY"})
    assert (error.path, error.rule, error.received) == ("title", "required", None)


def test_enum_error_lists_valid_options() -> None:
    error = _one(JOB, {**VALID_JOB, "status": "maybe"})
    assert error.rule == "one_of"
    assert error.options == STATUSES
    assert error.received == "maybe"


@pytest.mark.parametrize(
    ("field", "value", "rule", "expected"),
    [
        (FieldDef("n", FieldKind.NUMBER, minimum=0), -1, "minimum", 0),
        (FieldDef("n", FieldKind.NUMBER, maximum=10), 11, "maximum", 10),
        (FieldDef("t", FieldKind.TEXT, min_length=2), "a", "min_length", 2),
        (FieldDef("t", FieldKind.TEXT, max_length=3), "abcd", "max_length", 3),
        (FieldDef("t", FieldKind.TEXT, pattern="^a"), "b", "pattern", "^a"),
        (
            FieldDef("l", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT), min_items=2),
            ["a"],
            "min_items",
            2,
        ),
        (
            FieldDef("l", FieldKind.LIST, item=FieldDef("item", FieldKind.TEXT), max_items=1),
            ["a", "b"],
            "max_items",
            1,
        ),
        (FieldDef("n", FieldKind.NUMBER), "5", "type", "number"),
        (FieldDef("n", FieldKind.NUMBER), True, "type", "number"),
        (FieldDef("b", FieldKind.BOOLEAN), 1, "type", "boolean"),
        (FieldDef("t", FieldKind.TEXT), 5, "type", "text"),
    ],
)
def test_constraint_and_type_rules(field: FieldDef, value: Any, rule: str, expected: Any) -> None:
    error = _one(_type(field), {field.name: value})
    assert (error.path, error.rule, error.expected) == (field.name, rule, expected)


def test_a_number_keeps_its_integer_or_float_form() -> None:
    result = validate_record(_type(FieldDef("n", FieldKind.NUMBER)), {"n": 2020})
    assert result.values["n"] == 2020 and isinstance(result.values["n"], int)


def test_all_errors_come_back_together() -> None:
    values = {"title": "t" * 500, "status": "x", "company": 5}
    errors = validate_record(JOB, values).errors
    assert {e.path for e in errors} == {"title", "status", "company"}


def test_nested_and_list_paths() -> None:
    nested = validate_record(JOB, {**VALID_JOB, "salary": {"currency": "EURO"}}).errors
    assert [(e.path, e.rule) for e in nested] == [("salary.currency", "max_length")]
    listed = validate_record(JOB, {**VALID_JOB, "tags": ["ok", "x" * 41]}).errors
    assert [(e.path, e.rule) for e in listed] == [("tags[1]", "max_length")]


def test_unknown_field_inside_a_nested_value_is_rejected() -> None:
    errors = validate_record(JOB, {**VALID_JOB, "salary": {"bonus": 5}}).errors
    assert [(e.path, e.rule) for e in errors] == [("salary.bonus", "unknown_field")]


@pytest.mark.parametrize("value", ["tomorrow", "2026-13-40", "20261201", "2026-W49-1", 5])
def test_date_accepts_iso_day_only_and_rejects_the_rest(value: Any) -> None:
    error = _one(JOB, {**VALID_JOB, "applied_on": value})
    assert (error.rule, error.expected) == ("type", "date")


def test_date_accepts_an_iso_day() -> None:
    assert validate_record(JOB, {**VALID_JOB, "applied_on": "2026-12-01"}).errors == ()


def test_reference_is_checked_as_an_id_string_only() -> None:
    error = _one(JOB, {**VALID_JOB, "company": 5})
    assert (error.path, error.rule, error.expected) == ("company", "type", "reference")
    assert _one(JOB, {**VALID_JOB, "company": ""}).rule == "min_length"
    many = _one(JOB, {**VALID_JOB, "contacts": ["01A", 7]})
    assert many.path == "contacts[1]"


def test_not_a_number_values_are_refused() -> None:
    error = _one(_type(FieldDef("n", FieldKind.NUMBER)), {"n": float("nan")})
    assert error.rule == "type"


def test_a_huge_received_value_is_summarized_not_echoed() -> None:
    error = _one(JOB, {**VALID_JOB, "tags": ["a"] * 5000})
    assert error.rule == "max_items"
    assert "5000" in str(error.received) and len(str(error.received)) < 100
    long_text = _one(_type(FieldDef("t", FieldKind.TEXT, max_length=3)), {"t": "x" * 5000})
    assert len(str(long_text.received)) <= 210


def test_many_to_many_and_flat_shapes_validate() -> None:
    book = book_types()["Book"]
    assert (
        validate_record(book, {"title": "Dune", "authors": ["01A", "01B"], "year": 1965}).errors
        == ()
    )
    meeting = meeting_type()
    ok = {"title": "Sync", "held_on": "2026-12-01", "attendees": ["ana"]}
    assert validate_record(meeting, ok).errors == ()
    assert _one(meeting, {**ok, "attendees": []}).rule == "min_items"


def test_compile_is_deterministic_for_equal_definitions() -> None:
    first = compile_record_model(job_types()["Job"])
    second = compile_record_model(job_types()["Job"])
    payload = {**VALID_JOB, "status": "offer"}
    assert first.model_validate(payload).model_dump() == second.model_validate(payload).model_dump()


def test_a_pattern_the_engine_cannot_run_is_reported_when_compiling() -> None:
    bad = _type(FieldDef("t", FieldKind.TEXT, pattern="(?=a)"))
    with pytest.raises(RecordValidationError) as raised:
        compile_record_model(bad)
    assert raised.value.errors[0]["rule"] == "invalid_pattern"
    assert raised.value.errors[0]["path"] == "t"


def test_record_validation_error_is_a_validation_error_with_every_error() -> None:
    errors = validate_record(JOB, {"company": 5}).errors
    exc = RecordValidationError([e.as_dict() for e in errors])
    assert isinstance(exc, ValidationError)
    assert exc.status == 422 and exc.code == "record_invalid"
    assert [e["path"] for e in exc.errors] == [e.path for e in errors]
    assert exc.field == errors[0].path


_DEFAULTED = (
    FieldDef("n", FieldKind.NUMBER, minimum=0),
    FieldDef("resolved", FieldKind.BOOLEAN, default=False),
    FieldDef(
        "meta",
        FieldKind.OBJECT,
        fields=(FieldDef("level", FieldKind.TEXT, default="low"), FieldDef("x", FieldKind.TEXT)),
    ),
    FieldDef(
        "steps",
        FieldKind.LIST,
        item=FieldDef(
            "step", FieldKind.OBJECT, fields=(FieldDef("done", FieldKind.BOOLEAN, default=False),)
        ),
    ),
)


@pytest.mark.parametrize("n", [1, -1], ids=["valid", "breaks-a-rule"])
def test_a_rule_problem_changes_no_value_or_default(n: int) -> None:
    # The values stored for a record with a violation are the ones a valid save would store.
    type_def = _type(*_DEFAULTED)
    sent = {"n": n, "resolved": None, "meta": {"x": "y"}, "steps": [{}]}
    stored = validate_record(type_def, sent).values
    assert {k: v for k, v in stored.items() if k != "n"} == {
        k: v for k, v in validate_record(type_def, {**sent, "n": 1}).values.items() if k != "n"
    }
    assert stored["meta"] == {"level": "low", "x": "y"} and stored["steps"] == [{"done": False}]
    assert "resolved" not in stored  # a sent null clears the field; the default is for left out
