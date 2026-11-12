"""HttpClientBase.parse_json: one status-and-body check shared by every REST client."""

from __future__ import annotations

import httpx
import pytest

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, NotFoundError


class _Client(HttpClientBase):
    _BACKEND = "demo"
    _DISPLAY_NAME = "Demo"


def _client() -> _Client:
    return _Client(base_url="https://example.test", timeout=httpx.Timeout(5.0))


def _resp(status: int, **kwargs: object) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("GET", "https://example.test/x"), **kwargs)  # type: ignore[arg-type]


def test_an_expected_status_returns_the_parsed_body() -> None:
    assert _client().parse_json(_resp(200, json={"a": 1}), what="thing") == {"a": 1}


def test_any_status_in_expect_is_accepted() -> None:
    body = _client().parse_json(_resp(201, json={"id": 2}), expect=(200, 201), what="thing")
    assert body == {"id": 2}


def test_a_mapped_status_raises_the_callers_exception() -> None:
    with pytest.raises(NotFoundError, match="gone"):
        _client().parse_json(_resp(404), what="thing", status_map={404: NotFoundError("gone")})


def test_an_unexpected_status_names_the_operation_and_the_upstream_message() -> None:
    with pytest.raises(AdapterError, match=r"unexpected status 500 for thing.*boom"):
        _client().parse_json(_resp(500, json={"message": "boom"}), what="thing")


def test_a_status_not_in_the_map_still_fails_as_unexpected() -> None:
    with pytest.raises(AdapterError, match="unexpected status 403"):
        _client().parse_json(_resp(403), what="thing", status_map={404: NotFoundError("gone")})


def test_a_non_json_body_is_an_adapter_error_not_a_crash() -> None:
    with pytest.raises(AdapterError, match="not JSON"):
        _client().parse_json(_resp(200, text="<html>"), what="thing")
