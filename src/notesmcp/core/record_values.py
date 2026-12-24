"""Checks and canonical forms for the record field kinds that are more than a JSON type.

Each check takes the raw value and returns it in the form a record stores, or raises
``RuleError`` naming the rule that failed and what was expected. They are pure: a datetime
written without an offset or in words is resolved by the records service before it gets here.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Final
from urllib.parse import urlsplit, urlunsplit

MAX_URL_CHARS: Final = 2048
MAX_EMAIL_CHARS: Final = 254
MAX_PRECISION: Final = 4
DATETIME_EXAMPLE: Final = "a date and time with an offset, such as 2026-12-09T09:30:00Z"
CURRENCY_EXAMPLE: Final = "a three-letter currency code such as EUR"
MONEY_EXAMPLE: Final = '{"amount": "12.50", "currency": "EUR"}'

_AMOUNT: Final = re.compile(r"-?\d{1,15}(\.\d{1,6})?")
_ISO_DATETIME: Final = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")

# A record field by name, or (field, key) for one key inside it compared as a number (money).
FieldRef = str | tuple[str, str]

# Active ISO 4217 currency codes (snapshot, 2026).
CURRENCIES: Final[frozenset[str]] = frozenset(
    [
        "AED",
        "AFN",
        "ALL",
        "AMD",
        "ANG",
        "AOA",
        "ARS",
        "AUD",
        "AWG",
        "AZN",
        "BAM",
        "BBD",
        "BDT",
        "BGN",
        "BHD",
        "BIF",
        "BMD",
        "BND",
        "BOB",
        "BRL",
        "BSD",
        "BTN",
        "BWP",
        "BYN",
        "BZD",
        "CAD",
        "CDF",
        "CHF",
        "CLP",
        "CNY",
        "COP",
        "CRC",
        "CUP",
        "CVE",
        "CZK",
        "DJF",
        "DKK",
        "DOP",
        "DZD",
        "EGP",
        "ERN",
        "ETB",
        "EUR",
        "FJD",
        "FKP",
        "GBP",
        "GEL",
        "GHS",
        "GIP",
        "GMD",
        "GNF",
        "GTQ",
        "GYD",
        "HKD",
        "HNL",
        "HTG",
        "HUF",
        "IDR",
        "ILS",
        "INR",
        "IQD",
        "IRR",
        "ISK",
        "JMD",
        "JOD",
        "JPY",
        "KES",
        "KGS",
        "KHR",
        "KMF",
        "KPW",
        "KRW",
        "KWD",
        "KYD",
        "KZT",
        "LAK",
        "LBP",
        "LKR",
        "LRD",
        "LSL",
        "LYD",
        "MAD",
        "MDL",
        "MGA",
        "MKD",
        "MMK",
        "MNT",
        "MOP",
        "MRU",
        "MUR",
        "MVR",
        "MWK",
        "MXN",
        "MYR",
        "MZN",
        "NAD",
        "NGN",
        "NIO",
        "NOK",
        "NPR",
        "NZD",
        "OMR",
        "PAB",
        "PEN",
        "PGK",
        "PHP",
        "PKR",
        "PLN",
        "PYG",
        "QAR",
        "RON",
        "RSD",
        "RUB",
        "RWF",
        "SAR",
        "SBD",
        "SCR",
        "SDG",
        "SEK",
        "SGD",
        "SHP",
        "SLE",
        "SOS",
        "SRD",
        "SSP",
        "STN",
        "SVC",
        "SYP",
        "SZL",
        "THB",
        "TJS",
        "TMT",
        "TND",
        "TOP",
        "TRY",
        "TTD",
        "TWD",
        "TZS",
        "UAH",
        "UGX",
        "USD",
        "UYU",
        "UZS",
        "VES",
        "VND",
        "VUV",
        "WST",
        "XAF",
        "XCD",
        "XCG",
        "XOF",
        "XPF",
        "YER",
        "ZAR",
        "ZMW",
        "ZWG",
    ]
)


class RuleError(ValueError):
    """A failed check that names its rule, so error mapping needs no message parsing."""

    def __init__(self, rule: str, expected: Any) -> None:
        super().__init__(rule)
        self.rule = rule
        self.expected = expected


def has_offset(value: Any) -> bool:
    """Whether ``value`` is an ISO 8601 date and time that carries its own offset."""
    if not isinstance(value, str) or not _ISO_DATETIME.match(value):
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def utc_text(moment: datetime) -> str:
    """``moment`` as a record stores it: UTC, to the second, with a ``Z``."""
    return moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def check_datetime(value: Any) -> str:
    if not has_offset(value):
        raise RuleError("datetime", DATETIME_EXAMPLE)
    return utc_text(datetime.fromisoformat(value))


def check_url(value: Any) -> str:
    """An http or https address with a host and no user name or password in it."""
    expected = "an http or https address such as https://example.com/page"
    if not isinstance(value, str) or len(value) > MAX_URL_CHARS or any(c.isspace() for c in value):
        raise RuleError("url", expected)
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        raise RuleError("url", expected) from None
    if parts.scheme.lower() not in ("http", "https") or not host or "@" in parts.netloc:
        raise RuleError("url", expected)
    netloc = parts.netloc.lower()
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment))


def check_email(value: Any) -> str:
    """One ``@``, a domain with a dot, no spaces; the domain is stored lower-cased."""
    expected = "an email address such as name@example.com"
    if not isinstance(value, str) or len(value) > MAX_EMAIL_CHARS or value.count("@") != 1:
        raise RuleError("email", expected)
    local, domain = value.split("@")
    labels = domain.split(".")
    if not local or len(labels) < 2 or not all(labels) or any(c.isspace() for c in value):
        raise RuleError("email", expected)
    return f"{local}@{domain.lower()}"


def check_number(minimum: float | None, maximum: float | None) -> Callable[[Any], Any]:
    def check(value: Any) -> Any:
        is_number = isinstance(value, int | float) and not isinstance(value, bool)
        if not is_number or (isinstance(value, float) and not math.isfinite(value)):
            raise RuleError("type", "number")
        if minimum is not None and value < minimum:
            raise RuleError("minimum", minimum)
        if maximum is not None and value > maximum:
            raise RuleError("maximum", maximum)
        return value

    return check


def is_decimal_amount(text: str) -> bool:
    """Whether ``text`` is a money amount: digits, an optional point, no exponent."""
    return _AMOUNT.fullmatch(text) is not None


def check_money(
    fixed_currency: str | None, minimum: float | None, maximum: float | None
) -> Callable[[Any], dict[str, str]]:
    """A decimal-string amount and an ISO 4217 currency; a fixed currency fills a missing one."""

    def check(value: Any) -> dict[str, str]:
        if not isinstance(value, Mapping) or set(value) - {"amount", "currency"}:
            raise RuleError("money", MONEY_EXAMPLE)
        amount = value.get("amount")
        if not isinstance(amount, str) or not is_decimal_amount(amount):
            raise RuleError("money", "an amount written like 12.50")
        currency = value.get("currency", fixed_currency)
        currency = currency.upper() if isinstance(currency, str) else currency
        if fixed_currency is not None and currency != fixed_currency:
            raise RuleError("currency", fixed_currency)
        if not isinstance(currency, str) or currency not in CURRENCIES:
            raise RuleError("currency", CURRENCY_EXAMPLE)
        number = Decimal(amount)
        if minimum is not None and number < Decimal(str(minimum)):
            raise RuleError("minimum", minimum)
        if maximum is not None and number > Decimal(str(maximum)):
            raise RuleError("maximum", maximum)
        return {"amount": amount, "currency": currency}

    return check


__all__ = [
    "CURRENCIES",
    "CURRENCY_EXAMPLE",
    "DATETIME_EXAMPLE",
    "MAX_PRECISION",
    "MONEY_EXAMPLE",
    "FieldRef",
    "RuleError",
    "check_datetime",
    "check_email",
    "check_money",
    "check_number",
    "check_url",
    "has_offset",
    "is_decimal_amount",
    "utc_text",
]
