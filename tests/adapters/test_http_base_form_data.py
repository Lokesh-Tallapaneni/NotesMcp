"""HttpClientBase._request now supports form-encoded bodies via `data=`.

Pre-fix, callers needing application/x-www-form-urlencoded (Todoist Sync API
being the only current consumer) had to bypass `_request` and reimplement the
rate-limit + 5xx + 429 ladder. The unified parameter makes Todoist's `sync`
share the same translation contract as every other adapter call.
"""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
import respx
from httpx import Response

from notesmcp.adapters.http_base import HttpClientBase
from notesmcp.core.errors import AdapterError


class _StubClient(HttpClientBase):
    _BACKEND = "stub"
    _DISPLAY_NAME = "stub-api"

    def __init__(self) -> None:
        super().__init__(
            base_url="https://stub.example.com",
            timeout=httpx.Timeout(5.0),
        )

    def _build_auth_headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer t"}

    def _probe_path(self) -> str:
        return "/probe"


@pytest_asyncio.fixture
async def client() -> _StubClient:
    c = _StubClient()
    with respx.mock(base_url="https://stub.example.com", assert_all_called=False) as mock:
        mock.get("/probe").mock(return_value=Response(200, json={}))
        await c.open()
    yield c
    await c.close()


@pytest.mark.asyncio
async def test_request_accepts_form_data(client: _StubClient) -> None:
    from urllib.parse import parse_qs

    with respx.mock(base_url="https://stub.example.com", assert_all_called=False) as mock:
        route = mock.post("/echo").mock(return_value=Response(200, json={"ok": True}))
        resp = await client._request("POST", "/echo", data={"key": "value", "sync_token": "*"})
    assert resp.status_code == 200
    decoded = parse_qs(route.calls.last.request.content.decode())
    assert decoded == {"key": ["value"], "sync_token": ["*"]}


@pytest.mark.asyncio
async def test_request_rejects_both_json_and_data(client: _StubClient) -> None:
    with pytest.raises(ValueError, match="either `json` or `data`"):
        await client._request("POST", "/echo", json={"a": 1}, data={"b": "2"})


@pytest.mark.asyncio
async def test_request_data_path_still_translates_5xx(client: _StubClient) -> None:
    with respx.mock(base_url="https://stub.example.com", assert_all_called=False) as mock:
        mock.post("/echo").mock(return_value=Response(503))
        with pytest.raises(AdapterError, match="upstream error: 503"):
            await client._request("POST", "/echo", data={"k": "v"})


@pytest.mark.asyncio
async def test_request_data_path_still_translates_429(client: _StubClient) -> None:
    with respx.mock(base_url="https://stub.example.com", assert_all_called=False) as mock:
        mock.post("/echo").mock(return_value=Response(429))
        with pytest.raises(AdapterError, match="rate limit"):
            await client._request("POST", "/echo", data={"k": "v"})


@pytest.mark.asyncio
async def test_a_query_in_the_path_beside_params_is_refused_not_dropped(
    client: _StubClient,
) -> None:
    """httpx replaces a path's query when params are given; Azure lost ?fields= that way."""
    with respx.mock(base_url="https://stub.example.com", assert_all_called=False) as mock:
        route = mock.get("/items/5").mock(return_value=Response(200, json={}))
        with pytest.raises(ValueError, match="in params"):
            await client._request("GET", "/items/5?fields=tags", params={"v": "1"})
        assert not route.called
        # A path with its own query and no params is sent as written (a pager's next link).
        await client._request("GET", "/items/5?fields=tags")
    assert route.calls.last.request.url.params.get("fields") == "tags"
