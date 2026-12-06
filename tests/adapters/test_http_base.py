"""Tests for the shared HTTP base + error translation helpers."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
import pytest
import respx

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.adapters._http_errors import (
    extract_error_message,
    safe_json_dict,
    translate_http_error,
)
from notesmcp.core.errors import (
    AdapterError,
    ConfigError,
    NotFoundError,
    ValidationError,
)

_BASE = "https://example.test"


class _ProbeClient(HttpClientBase):
    """Concrete subclass used to exercise the base class in isolation."""

    _BACKEND: ClassVar[str] = "stub"
    _DISPLAY_NAME: ClassVar[str] = "Stub"

    def __init__(self) -> None:
        super().__init__(base_url=_BASE, timeout=httpx.Timeout(5.0))

    def _build_auth_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer test"}

    def _probe_path(self) -> str:
        return "/ping"

    def _interpret_probe_status(self, resp: httpx.Response) -> None:
        if resp.status_code == 401:
            raise ConfigError("stub auth failed")
        raise AdapterError(backend=self._BACKEND, message=f"probe {resp.status_code}")


async def _opened(mock: respx.MockRouter) -> _ProbeClient:
    mock.get("/ping", name="probe").mock(
        return_value=httpx.Response(
            200,
            json={"ok": True},
            headers={"X-RateLimit-Remaining": "500", "X-RateLimit-Reset": "2025-01-01T00:00:00Z"},
        )
    )
    c = _ProbeClient()
    await c.open()
    return c


# ---------------------------------------------------------------------------
# _request error translation
# ---------------------------------------------------------------------------


async def test_request_translates_429_to_AdapterError_with_resets_at() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = await _opened(mock)
        mock.get("/x", name="x").mock(return_value=httpx.Response(429))
        with pytest.raises(AdapterError, match=r"rate limit \(429\)"):
            await c._request("GET", "/x")
        await c.close()


async def test_request_translates_5xx_to_AdapterError() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = await _opened(mock)
        mock.get("/x", name="x").mock(return_value=httpx.Response(502))
        with pytest.raises(AdapterError, match="upstream error: 502"):
            await c._request("GET", "/x")
        await c.close()


async def test_request_translates_httpx_TransportError_to_AdapterError() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = await _opened(mock)
        mock.get("/x", name="x").mock(side_effect=httpx.ConnectError("boom"))
        with pytest.raises(AdapterError, match="cannot reach Stub"):
            await c._request("GET", "/x")
        await c.close()


async def test_rate_limit_zero_pre_check_raises_without_network_call() -> None:
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        mock.get("/ping", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={},
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "soon"},
            )
        )
        c = _ProbeClient()
        await c.open()
        route = mock.get("/never", name="never").mock(return_value=httpx.Response(200))
        with pytest.raises(AdapterError, match="rate limit exhausted"):
            await c._request("GET", "/never")
        assert not route.called
        await c.close()


async def test_record_rate_limit_parses_X_RateLimit_headers() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = await _opened(mock)
        assert c._ratelimit_remaining == 500
        assert c._ratelimit_resets_at == "2025-01-01T00:00:00Z"
        await c.close()


# ---------------------------------------------------------------------------
# translate_http_error mapping
# ---------------------------------------------------------------------------


def _resp(status: int, *, body: Any | None = None, text: str | None = None) -> httpx.Response:
    if body is not None:
        return httpx.Response(status, json=body)
    return httpx.Response(status, text=text or "")


def test_translate_http_error_404_to_NotFoundError() -> None:
    err = translate_http_error(
        _resp(404, body={"message": "no such item"}),
        backend="github",
        what="get item",
    )
    assert isinstance(err, NotFoundError)
    assert "no such item" in str(err)


def test_translate_http_error_401_to_ConfigError() -> None:
    err = translate_http_error(
        _resp(401, body={"message": "Bad creds"}),
        backend="azure",
        what="update",
    )
    assert isinstance(err, ConfigError)
    assert "azure auth failed" in str(err)
    assert "Bad creds" not in str(err), "the upstream body is logged, never sent to callers"


def test_translate_http_error_422_to_ValidationError() -> None:
    err = translate_http_error(
        _resp(422, body={"message": "Title is required"}),
        backend="github",
        what="create",
    )
    assert isinstance(err, ValidationError)
    assert err.field == "payload"
    assert err.reason == "Title is required"


def test_translate_http_error_unknown_status_to_AdapterError() -> None:
    err = translate_http_error(
        _resp(418, body={"message": "teapot"}),
        backend="todoist",
        what="brew",
    )
    assert isinstance(err, AdapterError)
    assert err.backend == "todoist"
    assert "418" in str(err)


def test_extract_error_message_falls_back_to_text_when_no_json() -> None:
    assert extract_error_message(_resp(500, text="raw body")) == "raw body"


def test_extract_error_message_truncates_to_max_len() -> None:
    long = "x" * 500
    assert extract_error_message(_resp(500, text=long), max_len=10) == "x" * 10


def test_safe_json_dict_returns_empty_on_non_dict() -> None:
    assert safe_json_dict(_resp(200, body=["a", "b"])) == {}
    assert safe_json_dict(_resp(200, text="not json")) == {}
