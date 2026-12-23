"""Authenticator codes follow RFC 6238, so every authenticator app shows the code we expect."""

from __future__ import annotations

import base64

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


@pytest.mark.parametrize(
    ("typed", "accepted"),
    [
        ("\u0662\u0668\u0667\u0660\u0668\u0662", True),  # 287082 in Arabic-Indic digits
        ("\uff12\uff18\uff17\uff10\uff18\uff12", True),  # 287082 in full-width digits
        ("\u0661\u0662\u0663\u0664\u0665\u0666", False),  # 123456: the wrong code
        ("\u00b2\u00b2\u00b2\u00b2\u00b2\u00b2", False),  # superscripts: digits, not decimals
    ],
)
def test_the_code_typed_in_another_script_is_read_as_its_digits(typed: str, accepted: bool) -> None:
    """Never a TypeError from compare_digest (a 500 at sign-in) for digits outside ASCII."""
    assert (totp.matching_step(RFC_SECRET, typed, 59) is not None) is accepted
