"""The GitHub headers and rate-limit parsing the shared client reads from every response."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from notesmcp.adapters.github.client import _GitHubClient, github_auth_headers, parse_next_link


def _recorded(headers: dict[str, str]) -> tuple[int | None, datetime | None]:
    client = _GitHubClient(token="t")
    client._record_rate_limit(httpx.Response(200, headers=headers))
    return client.ratelimit_remaining, client.ratelimit_reset_wallclock


def test_the_headers_carry_the_token_and_the_api_version() -> None:
    headers = github_auth_headers("tok")
    assert headers["Authorization"] == "Bearer tok"
    assert headers["Accept"] == "application/vnd.github+json"
    assert headers["X-GitHub-Api-Version"] == "2022-11-28" and "notesmcp" in headers["User-Agent"]


def test_a_full_set_of_rate_limit_headers_is_read() -> None:
    remaining, resets = _recorded(
        {"X-RateLimit-Remaining": "42", "X-RateLimit-Reset": "1800000000"}
    )
    assert remaining == 42 and resets == datetime.fromtimestamp(1800000000, tz=UTC)


def test_missing_headers_give_none_not_an_error() -> None:
    assert _recorded({}) == (None, None)


@pytest.mark.parametrize("bad", ["", "abc", "1.5", "-"])
def test_malformed_values_are_ignored_independently(bad: str) -> None:
    remaining, resets = _recorded({"X-RateLimit-Remaining": bad, "X-RateLimit-Reset": "1800000000"})
    assert remaining is None and resets is not None
    remaining, resets = _recorded({"X-RateLimit-Remaining": "7", "X-RateLimit-Reset": bad})
    assert remaining == 7 and resets is None


def test_an_absurd_reset_timestamp_does_not_raise() -> None:
    _, resets = _recorded(
        {"X-RateLimit-Remaining": "1", "X-RateLimit-Reset": "99999999999999999999"}
    )
    assert resets is None


def test_parse_next_link_extracts_next_only() -> None:
    header = (
        '<https://api.github.com/x?page=2>; rel="next", '
        '<https://api.github.com/x?page=5>; rel="last"'
    )
    assert parse_next_link(header) == "https://api.github.com/x?page=2"


def test_parse_next_link_returns_none_for_last_page() -> None:
    assert parse_next_link('<https://api.github.com/x?page=1>; rel="prev"') is None
    assert parse_next_link(None) is None
    assert parse_next_link("") is None
