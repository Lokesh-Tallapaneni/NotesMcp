"""C1 (design C01): the sign-in password is hashed with scrypt and checked in constant time."""

from __future__ import annotations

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
    assert "same password" not in one and one.startswith("scrypt$16384$8$1$")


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
