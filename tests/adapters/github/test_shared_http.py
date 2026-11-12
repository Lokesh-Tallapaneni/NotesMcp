"""The GitHub headers and rate-limit parsing the adapter client and the source both use."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from notesmcp.adapters.github.client import github_auth_headers, parse_github_rate_limit


def test_the_headers_carry_the_token_and_the_api_version() -> None:
    headers = github_auth_headers("tok")
    assert headers["Authorization"] == "Bearer tok"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["X-GitHub-Api-Version"] == "2022-11-28" and "notesmcp" in headers["User-Agent"]


def test_a_full_set_of_rate_limit_headers_is_read() -> None:
    remaining, resets = parse_github_rate_limit(
        httpx.Headers({"X-RateLimit-Remaining": "42", "X-RateLimit-Reset": "1800000000"})
    )
    assert remaining == 42 and resets == datetime.fromtimestamp(1800000000, tz=UTC)


def test_missing_headers_give_none_not_an_error() -> None:
    assert parse_github_rate_limit(httpx.Headers({})) == (None, None)


@pytest.mark.parametrize("bad", ["", "abc", "1.5", "-"])
def test_malformed_values_are_ignored_independently(bad: str) -> None:
    remaining, resets = parse_github_rate_limit(
        httpx.Headers({"X-RateLimit-Remaining": bad, "X-RateLimit-Reset": "1800000000"})
    )
    assert remaining is None and resets is not None
    remaining, resets = parse_github_rate_limit(
        httpx.Headers({"X-RateLimit-Remaining": "7", "X-RateLimit-Reset": bad})
    )
    assert remaining == 7 and resets is None


def test_an_absurd_reset_timestamp_does_not_raise() -> None:
    _, resets = parse_github_rate_limit(
        httpx.Headers({"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "99999999999999999999"})
    )
    assert resets is None
