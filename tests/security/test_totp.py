"""Authenticator codes follow RFC 6238, so every authenticator app shows the code we expect."""

from __future__ import annotations

import base64
from urllib.parse import parse_qs, urlsplit

import pytest

from notesmcp.security import totp

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode().rstrip("=")


@pytest.mark.parametrize(
    ("unix_time", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_codes_match_the_rfc_6238_vectors(unix_time: int, code: str) -> None:
    assert totp.code_for(RFC_SECRET, totp.step_at(unix_time)) == code


@pytest.mark.parametrize(
    ("offset", "accepted"), [(-2, False), (-1, True), (0, True), (1, True), (2, False)]
)
def test_a_code_one_step_early_or_late_is_accepted_for_a_clock_a_little_off(
    offset: int, accepted: bool
) -> None:
    now = 1_700_000_000.0
    code = totp.code_for(RFC_SECRET, totp.step_at(now) + offset)
    assert (totp.matching_step(RFC_SECRET, code, now) is not None) is accepted


def test_a_code_already_used_is_refused() -> None:
    now = 1_700_000_000.0
    step = totp.step_at(now)
    code = totp.code_for(RFC_SECRET, step)
    assert totp.matching_step(RFC_SECRET, code, now, after=step - 1) == step
    assert totp.matching_step(RFC_SECRET, code, now, after=step) is None


@pytest.mark.parametrize("typed", ["", "12345", "1234567", "abcdef", "12 34 5x"])
def test_anything_but_six_digits_is_refused(typed: str) -> None:
    assert totp.matching_step(RFC_SECRET, typed, 1_700_000_000.0) is None


def test_spaces_inside_a_code_are_ignored() -> None:
    now = 1_700_000_000.0
    code = totp.code_for(RFC_SECRET, totp.step_at(now))
    assert totp.matching_step(RFC_SECRET, f"{code[:3]} {code[3:]}", now) is not None


def test_the_setup_address_is_what_authenticator_apps_read() -> None:
    secret = totp.new_secret()
    parts = urlsplit(totp.setup_uri(secret, account="notes.example"))
    assert (parts.scheme, parts.netloc, parts.path) == (
        "otpauth",
        "totp",
        "/NotesMCP%3Anotes.example",
    )
    query = parse_qs(parts.query)
    assert query == {"secret": [secret], "issuer": ["NotesMCP"], "digits": ["6"], "period": ["30"]}
    assert len(secret) == 32 and "=" not in secret
