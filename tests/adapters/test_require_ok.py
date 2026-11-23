"""HttpClientBase.require_ok: one rule for 'this write failed'."""

from __future__ import annotations

import httpx
import pytest

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError


class _Client(HttpClientBase):
    _BACKEND = "demo"


def _client() -> _Client:
    return _Client(base_url="https://example.test", timeout=httpx.Timeout(5.0))


@pytest.mark.parametrize("status", [200, 201, 204, 299])
def test_successful_statuses_pass(status: int) -> None:
    _client().require_ok(httpx.Response(status), "task close")


@pytest.mark.parametrize("status", [301, 302, 304, 307, 400, 401, 404, 429, 500, 503])
def test_client_and_server_errors_raise_with_the_operation_and_status(status: int) -> None:
    with pytest.raises(AdapterError) as err:
        _client().require_ok(httpx.Response(status), "demo task close")
    assert f"demo task close failed: {status}" in str(err.value)
    assert err.value.backend == "demo"
