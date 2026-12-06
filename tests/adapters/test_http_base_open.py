"""``HttpClientBase.ensure_open``: one open, a probe unless the client opts out (audit P2-8)."""

from __future__ import annotations

from typing import ClassVar

import httpx
import pytest
import respx
from httpx import Response

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.errors import AdapterError

_BASE = "https://api.example.test"


class _Client(HttpClientBase):
    _BACKEND: ClassVar[str] = "example"

    def __init__(self) -> None:
        super().__init__(base_url=_BASE, timeout=httpx.Timeout(5.0))

    def _build_auth_headers(self) -> dict[str, str]:
        return {}

    def _probe_path(self) -> str:
        return "/me"


class _NoProbe(_Client):
    _PROBE_ON_OPEN: ClassVar[bool] = False


async def test_a_request_opens_the_client_once_with_the_probe() -> None:
    client = _Client()
    with respx.mock(base_url=_BASE) as mock:
        probe = mock.get("/me").mock(return_value=Response(200, json={}))
        mock.get("/items").mock(return_value=Response(200, json=[]))
        await client._request("GET", "/items")
        await client._request("GET", "/items")
        await client.ensure_open()
    assert probe.call_count == 1
    await client.close()


async def test_a_client_that_opts_out_opens_without_the_probe() -> None:
    client = _NoProbe()
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        probe = mock.get("/me").mock(return_value=Response(200, json={}))
        mock.get("/items").mock(return_value=Response(200, json=[]))
        await client._request("GET", "/items")
    assert probe.call_count == 0
    await client.close()


async def test_a_failed_open_is_retried_by_the_next_request() -> None:
    client = _Client()
    with respx.mock(base_url=_BASE) as mock:
        probe = mock.get("/me").mock(
            side_effect=[httpx.ConnectError("down"), Response(200, json={})]
        )
        mock.get("/items").mock(return_value=Response(200, json=[]))
        with pytest.raises(AdapterError, match="cannot reach"):
            await client._request("GET", "/items")
        await client._request("GET", "/items")
    assert probe.call_count == 2
    await client.close()
