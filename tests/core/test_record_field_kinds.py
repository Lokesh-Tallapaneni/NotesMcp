"""The datetime, url, email, money and percent field kinds: values, rules, defaults and keys."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.core.record_model import resolve_datetimes, validate_record
from notesmcp.core.record_values import RuleError
from notesmcp.core.records import (
    MISSING,
    FieldDef,
    FieldKind,
    RecordTypeDef,
    check_schema,
    normalize_key,
)


def _type(*fields: FieldDef, keys: tuple[str, ...] = ()) -> RecordTypeDef:
    return RecordTypeDef(name="T", purpose="p", fields=tuple(fields), key_fields=keys)


def _check(field: FieldDef, value: Any) -> tuple[Any, list[tuple[str, Any]]]:
    result = validate_record(_type(field), {field.name: value})
    return result.values.get(field.name), [(e.rule, e.expected) for e in result.errors]


WHEN = FieldDef("when", FieldKind.DATETIME)
SITE = FieldDef("site", FieldKind.URL)
MAIL = FieldDef("mail", FieldKind.EMAIL)
PRICE = FieldDef("price", FieldKind.MONEY, currency="EUR", minimum=0)
ANY_PRICE = FieldDef("price", FieldKind.MONEY)
SHARE = FieldDef("share", FieldKind.PERCENT, minimum=0, maximum=1, precision=1)


@pytest.mark.parametrize(
    ("field", "given", "stored"),
    [
        (WHEN, "2026-12-09T10:30:00+01:00", "2026-12-09T09:30:00Z"),
        (WHEN, "2026-12-09T09:30Z", "2026-12-09T09:30:00Z"),
        (SITE, "HTTPS://Example.COM/Path?q=A", "https://example.com/Path?q=A"),
        (SITE, "http://example.com:8080/x", "http://example.com:8080/x"),
        (MAIL, "Ann.Lee@Example.COM", "Ann.Lee@example.com"),
        (PRICE, {"amount": "12.50"}, {"amount": "12.50", "currency": "EUR"}),
        (ANY_PRICE, {"amount": "-3", "currency": "usd"}, {"amount": "-3", "currency": "USD"}),
        (SHARE, 0.25, 0.25),
    ],
)
def test_a_valid_value_is_stored_in_its_canonical_form(
    field: FieldDef, given: Any, stored: Any
) -> None:
    assert _check(field, given) == (stored, [])


@pytest.mark.parametrize(
    ("field", "given", "rule"),
    [
        (WHEN, "2026-12-09T09:30", "datetime"),
        (WHEN, "friday", "datetime"),
        (WHEN, 1733736600, "datetime"),
        (SITE, "javascript:alert(1)", "url"),
        (SITE, "data:text/html,hi", "url"),
        (SITE, "https://user:pw@example.com", "url"),
        (SITE, "https://", "url"),
        (SITE, "https://example.com/" + "a" * 2048, "url"),
        (SITE, "https://exa mple.com", "url"),
        (MAIL, "ann@example", "email"),
        (MAIL, "ann@@example.com", "email"),
        (MAIL, "an n@example.com", "email"),
        (MAIL, "@example.com", "email"),
        (PRICE, {"amount": "12,50"}, "money"),
        (PRICE, {"amount": 12.5}, "money"),
        (PRICE, {"amount": "1e3"}, "money"),
        (PRICE, {"amount": "1", "note": "x"}, "money"),
        (PRICE, "12.50", "money"),
        (PRICE, {"amount": "1", "currency": "USD"}, "currency"),
        (ANY_PRICE, {"amount": "1", "currency": "ZZZ"}, "currency"),
        (ANY_PRICE, {"amount": "1", "currency": "XXQ"}, "currency"),
        # A list or object is a wrong value like any other, never a crash on hashing it.
        (ANY_PRICE, {"amount": "1", "currency": ["EUR"]}, "currency"),
        (ANY_PRICE, {"amount": "1", "currency": {"code": "EUR"}}, "currency"),
        (ANY_PRICE, {"amount": "1"}, "currency"),
        (PRICE, {"amount": "-0.01"}, "minimum"),
        (SHARE, 1.5, "maximum"),
        (SHARE, "25%", "type"),
    ],
)
def test_each_rule_names_itself(field: FieldDef, given: Any, rule: str) -> None:
    _, errors = _check(field, given)
    assert [r for r, _ in errors] == [rule]


def test_a_fixed_currency_is_the_one_a_wrong_currency_is_told() -> None:
    assert _check(PRICE, {"amount": "1", "currency": "USD"})[1] == [("currency", "EUR")]


@pytest.mark.parametrize(
    "field",
    [
        FieldDef("when", FieldKind.DATETIME, default="tomorrow"),
        FieldDef("site", FieldKind.URL, default="ftp://example.com"),
        FieldDef("mail", FieldKind.EMAIL, default="nobody"),
        FieldDef("price", FieldKind.MONEY, currency="EUR", default={"amount": "x"}),
        FieldDef("share", FieldKind.PERCENT, maximum=1, default=2),
    ],
)
def test_a_bad_default_is_refused_when_the_type_is_saved(field: FieldDef) -> None:
    assert [e.rule for e in check_schema(_type(field))] == ["default_invalid"]


def test_a_good_default_saves() -> None:
    field = FieldDef("price", FieldKind.MONEY, currency="EUR", default={"amount": "0"})
    assert field.default is not MISSING and check_schema(_type(field)) == []


@pytest.mark.parametrize(
    ("field", "rule"),
    [
        (FieldDef("n", FieldKind.NUMBER, currency="EUR"), "invalid_attribute"),
        (FieldDef("n", FieldKind.NUMBER, precision=2), "invalid_attribute"),
        (FieldDef("p", FieldKind.MONEY, currency="XYZ"), "currency"),
        (FieldDef("p", FieldKind.PERCENT, precision=5), "precision"),
    ],
)
def test_currency_and_precision_belong_to_their_kind(field: FieldDef, rule: str) -> None:
    assert [e.rule for e in check_schema(_type(field))] == [rule]


def test_currency_and_precision_survive_a_round_trip() -> None:
    for field in (PRICE, SHARE):
        assert FieldDef.from_json(field.to_json()) == field


@pytest.mark.parametrize(
    ("field", "first", "second"),
    [
        (
            FieldDef("when", FieldKind.DATETIME, required=True),
            "2026-12-09T10:30:00+01:00",
            "2026-12-09T09:30:00Z",
        ),
        (FieldDef("mail", FieldKind.EMAIL, required=True), "Ann@Example.com", "ann@example.COM"),
        (
            FieldDef("site", FieldKind.URL, required=True),
            "HTTPS://Example.com/Page",
            "https://example.com/Page",
        ),
    ],
)
def test_the_new_key_kinds_match_their_canonical_form(
    field: FieldDef, first: str, second: str
) -> None:
    type_def = _type(field, keys=(field.name,))
    assert check_schema(type_def) == []
    stored = [validate_record(type_def, {field.name: v}).values for v in (first, second)]
    assert normalize_key(type_def, stored[0]) == normalize_key(type_def, stored[1])


def test_a_web_address_path_keeps_its_case_in_the_key() -> None:
    field = FieldDef("site", FieldKind.URL, required=True)
    type_def = _type(field, keys=("site",))
    one = normalize_key(type_def, {"site": "https://example.com/Page"})
    other = normalize_key(type_def, {"site": "https://example.com/page"})
    assert one != other


@pytest.mark.parametrize("kind", [FieldKind.MONEY, FieldKind.PERCENT])
def test_money_and_percent_are_not_keys(kind: FieldKind) -> None:
    type_def = _type(FieldDef("v", kind, required=True), keys=("v",))
    assert [e.rule for e in check_schema(type_def)] == ["invalid_key_field"]


def test_datetimes_without_an_offset_go_through_the_resolver_nested_too() -> None:
    nested = FieldDef("slot", FieldKind.OBJECT, fields=(WHEN,))
    many = FieldDef("times", FieldKind.LIST, item=WHEN)
    seen: list[str] = []

    def resolve(text: str) -> str:
        seen.append(text)
        if text == "never":
            raise RuleError("datetime", "a time")
        return "2026-01-01T00:00:00Z"

    values = {
        "when": "fri 3pm",
        "slot": {"when": "2026-12-09T09:30:00Z"},
        "times": ["mon", "never"],
    }
    out, errors = resolve_datetimes((WHEN, nested, many), values, resolve)
    assert seen == ["fri 3pm", "mon", "never"]
    assert out["when"] == "2026-01-01T00:00:00Z"
    assert out["slot"] == {"when": "2026-12-09T09:30:00Z"}
    assert out["times"] == ["2026-01-01T00:00:00Z", "never"]
    assert [(e.path, e.rule) for e in errors] == [("times[1]", "datetime")]
