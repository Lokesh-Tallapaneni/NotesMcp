"""HttpClientBase.require_ok: one rule for 'this write failed', for every provider.

A provider's 404 or 400 is not an outage: it used to reach the client as 503 "service
unavailable", which retry logic and the UI read as transient (S7-01).
"""

from __future__ import annotations

import httpx
import pytest

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.errors import AdapterError, ConflictError, NotFoundError, ValidationError


class _Client(HttpClientBase):
    _BACKEND = "demo"


def _client() -> _Client:
    return _Client(base_url="https://example.test", timeout=httpx.Timeout(5.0))


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_successful_statuses_pass(status: int) -> None:
    _client().require_ok(httpx.Response(status), "task close")


def test_a_missing_resource_is_not_found() -> None:
    with pytest.raises(NotFoundError, match="demo task close"):
        _client().require_ok(httpx.Response(404), "demo task close")


@pytest.mark.parametrize("status", [400, 422])
def test_a_refused_payload_is_a_validation_error_with_the_providers_reason(status: int) -> None:
    resp = httpx.Response(status, json={"message": "state 'Shipped' is not in this process"})
    with pytest.raises(ValidationError) as err:
        _client().require_ok(resp, "demo work item update")
    assert "state 'Shipped' is not in this process" in str(err.value)


def test_a_status_map_wins_over_the_defaults() -> None:
    gone = ConflictError("the task was merged into another")
    with pytest.raises(ConflictError):
        _client().require_ok(httpx.Response(404), "demo task close", status_map={404: gone})


def test_a_redirect_is_a_failure_that_names_where_it_moved() -> None:
    resp = httpx.Response(301, headers={"Location": "https://example.test/new"})
    with pytest.raises(AdapterError, match=r"failed: 301 \(moved to https://example.test/new\)"):
        _client().require_ok(resp, "demo issue patch")


@pytest.mark.parametrize("status", [302, 304, 307, 401, 429, 500, 503])
def test_other_failures_raise_with_the_operation_and_status(status: int) -> None:
    with pytest.raises(AdapterError) as err:
        _client().require_ok(httpx.Response(status), "demo task close")
    assert f"demo task close failed: {status}" in str(err.value)
    assert err.value.backend == "demo"
