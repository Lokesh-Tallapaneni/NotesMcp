"""One bounded retry for idempotent requests on 429 and 5xx, honouring Retry-After."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import ClassVar

import httpx
import pytest
import respx

from notesmcp.adapters import _http_base
from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.adapters.notion.client import _NotionClient
from notesmcp.core.errors import AdapterError

_BASE = "https://example.test"
_T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class _Client(HttpClientBase):
    _BACKEND: ClassVar[str] = "stub"

    def __init__(self) -> None:
        super().__init__(base_url=_BASE, timeout=httpx.Timeout(5.0), clock=lambda: _T0)

    def _build_auth_headers(self) -> dict[str, str]:
        return {}

    def _probe_path(self) -> str:
        return "/ping"


@pytest.fixture
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    recorded: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        recorded.append(seconds)

    monkeypatch.setattr(_http_base, "_retry_sleep", fake_sleep)
    return recorded


async def _client() -> _Client:
    client = _Client()
    await client.connect()
    return client


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_get_is_retried_once_after_the_announced_wait(
    status: int, waits: list[float]
) -> None:
    with respx.mock(base_url=_BASE) as mock:
        route = mock.get("/x").mock(
            side_effect=[
                httpx.Response(status, headers={"Retry-After": "7"}),
                httpx.Response(200, json={}),
            ]
        )
        client = await _client()
        resp = await client._request("GET", "/x")
        await client.close()
    assert resp.status_code == 200 and route.call_count == 2
    assert waits == [7.0]


async def test_an_http_date_retry_after_is_read_against_the_clock(waits: list[float]) -> None:
    when = format_datetime(_T0 + timedelta(seconds=12), usegmt=True)
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/x").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": when}),
                httpx.Response(200, json={}),
            ]
        )
        client = await _client()
        await client._request("GET", "/x")
        await client.close()
    assert waits == [12.0]


async def test_a_second_failure_is_not_retried_again(waits: list[float]) -> None:
    with respx.mock(base_url=_BASE) as mock:
        route = mock.get("/x").mock(return_value=httpx.Response(503))
        client = await _client()
        with pytest.raises(AdapterError, match="503"):
            await client._request("GET", "/x")
        await client.close()
    assert route.call_count == 2 and len(waits) == 1


async def test_a_wait_above_the_cap_fails_at_once(waits: list[float]) -> None:
    with respx.mock(base_url=_BASE) as mock:
        route = mock.get("/x").mock(
            return_value=httpx.Response(429, headers={"Retry-After": "3600"})
        )
        client = await _client()
        with pytest.raises(AdapterError, match="429"):
            await client._request("GET", "/x")
        await client.close()
    assert route.call_count == 1 and waits == []


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE", "PUT"])
async def test_non_idempotent_methods_are_never_retried(method: str, waits: list[float]) -> None:
    with respx.mock(base_url=_BASE) as mock:
        route = mock.route(method=method, path="/x").mock(
            return_value=httpx.Response(503, headers={"Retry-After": "1"})
        )
        client = await _client()
        with pytest.raises(AdapterError):
            await client._request(method, "/x", json={})
        await client.close()
    assert route.call_count == 1 and waits == []


async def test_a_notion_database_query_is_retried_after_its_429(waits: list[float]) -> None:
    with respx.mock(base_url="https://api.notion.com") as mock:
        route = mock.post("/v1/databases/db/query").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "2"}),
                httpx.Response(200, json={"results": [{"id": "p"}], "has_more": False}),
            ]
        )
        client = _NotionClient(token="t", database_id="db")
        await client.connect()
        pages = await client.query_database("db")
        await client.close()
    assert pages == [{"id": "p"}] and route.call_count == 2 and waits == [2.0]


async def test_next_retry_after_is_the_reset_only_while_the_limit_is_spent() -> None:
    client = _Client()
    assert client.next_retry_after is None
    reset = _T0 + timedelta(minutes=5)
    client._ratelimit_remaining = 0
    client._ratelimit_reset_wallclock = reset
    assert client.next_retry_after == reset
    client._ratelimit_remaining = 10
    assert client.next_retry_after is None
