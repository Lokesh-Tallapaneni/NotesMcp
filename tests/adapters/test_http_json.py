"""HttpClientBase._json: one status check and JSON parse with a uniform error."""

from __future__ import annotations

from typing import ClassVar

import httpx
import pytest

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.core.errors import AdapterError


class _Client(HttpClientBase):
    _BACKEND: ClassVar[str] = "demo"
    _DISPLAY_NAME: ClassVar[str] = "Demo"

    def _probe_path(self) -> str:
        return "/ping"


def _client(handler) -> _Client:  # type: ignore[no-untyped-def]
    client = _Client(base_url="https://demo.test", timeout=httpx.Timeout(5))
    client._http = httpx.AsyncClient(
        base_url="https://demo.test", transport=httpx.MockTransport(handler)
    )
    return client


async def test_a_200_json_body_is_returned_parsed() -> None:
    client = _client(lambda req: httpx.Response(200, json={"items": [1, 2]}))
    assert await client._json("GET", "/things") == {"items": [1, 2]}


async def test_other_expected_statuses_are_accepted() -> None:
    client = _client(lambda req: httpx.Response(201, json={"id": 7}))
    assert await client._json("POST", "/things", expect={200, 201}, json={}) == {"id": 7}


async def test_an_unexpected_status_names_what_failed_and_the_upstream_message() -> None:
    client = _client(lambda req: httpx.Response(404, json={"message": "no such thing"}))
    with pytest.raises(AdapterError, match=r"unexpected status 404 for the query: no such thing"):
        await client._json("GET", "/things", what="the query")


async def test_the_path_is_the_default_label() -> None:
    client = _client(lambda req: httpx.Response(403, text="forbidden"))
    with pytest.raises(AdapterError, match=r"for /things: forbidden"):
        await client._json("GET", "/things")


async def test_a_body_that_is_not_json_is_an_adapter_error() -> None:
    client = _client(lambda req: httpx.Response(200, text="<html>oops</html>"))
    with pytest.raises(AdapterError, match="not JSON"):
        await client._json("GET", "/things", what="the list")


async def test_server_errors_keep_their_existing_translation() -> None:
    client = _client(lambda req: httpx.Response(503, text="down"))
    with pytest.raises(AdapterError, match="upstream error: 503"):
        await client._json("GET", "/things")
