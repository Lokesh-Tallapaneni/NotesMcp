"""C1 (design C01): the sign-in password is hashed with scrypt and checked in constant time."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from notesmcp.security.password import MIN_LENGTH, hash_password, verify_password


def test_s01_a_password_verifies_and_a_wrong_one_does_not() -> None:
    encoded = hash_password("correct horse battery")
    assert verify_password("correct horse battery", encoded)
    assert not verify_password("correct horse batterx", encoded)
    assert not verify_password("", encoded)


def test_the_hash_is_salted_and_never_contains_the_password() -> None:
    one, two = hash_password("same password!!"), hash_password("same password!!")
    assert one != two
    assert "same password" not in one and one.startswith("scrypt$131072$8$1$")


def test_parameters_come_from_the_stored_string() -> None:
    cheap = hash_password("another password", n=2**10)
    assert cheap.split("$")[1] == "1024" and verify_password("another password", cheap)


@pytest.mark.parametrize(
    "bad", [None, "", "plain", "scrypt$x$8$1$AAAA$AAAA", "md5$1$2$3$a$b", "scrypt$1$2$3$a"]
)
def test_a_malformed_hash_is_a_plain_false(bad: str | None) -> None:
    assert verify_password("anything", bad) is False


def test_a_tampered_hash_fails() -> None:
    encoded = hash_password("tamper with me")
    head, digest = encoded.rsplit("$", 1)
    flipped = ("A" if digest[0] != "A" else "B") + digest[1:]
    assert not verify_password("tamper with me", f"{head}${flipped}")


def test_the_minimum_length_is_ten() -> None:
    assert MIN_LENGTH == 10


def test_new_hashes_use_the_owasp_scrypt_cost() -> None:
    _, n, r, p, _, _ = hash_password("a long enough password").split("$")
    assert (int(n), int(r), int(p)) == (2**17, 8, 1)


def test_a_hash_naming_an_absurd_cost_is_refused_without_running_it() -> None:
    salt = base64.b64encode(b"s" * 16).decode()
    digest = base64.b64encode(b"d" * 32).decode()
    assert verify_password("x", f"scrypt${2**30}$8$1${salt}${digest}") is False


def test_sign_in_and_password_change_hash_off_the_event_loop() -> None:
    web = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
    signin = (web / "pages" / "settings" / "security.py").read_text(encoding="utf-8")
    change = (web / "api" / "settings.py").read_text(encoding="utf-8")
    assert "asyncio.to_thread(\n            verify_password" in signin
    assert "asyncio.to_thread(\n        check_new_password" in change
