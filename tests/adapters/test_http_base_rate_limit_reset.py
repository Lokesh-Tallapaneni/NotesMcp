"""The rate-limit guard refuses requests only until the reset time the backend announced."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import ClassVar

import httpx
import pytest
import respx

from notesmcp.adapters._http_base import HttpClientBase
from notesmcp.adapters.github.client import _GitHubClient
from notesmcp.core.errors import AdapterError

_BASE = "https://example.test"
_T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = _T0

    def __call__(self) -> datetime:
        return self.now


class _Client(HttpClientBase):
    _BACKEND: ClassVar[str] = "stub"

    def __init__(self, clock: _Clock) -> None:
        super().__init__(base_url=_BASE, timeout=httpx.Timeout(5.0), clock=clock)

    def _build_auth_headers(self) -> dict[str, str]:
        return {}

    def _probe_path(self) -> str:
        return "/ping"


async def _exhausted(mock: respx.MockRouter, clock: _Clock, reset: str) -> _Client:
    mock.get("/ping").mock(
        return_value=httpx.Response(
            200, json={}, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": reset}
        )
    )
    client = _Client(clock)
    await client.open()
    return client


async def test_requests_are_refused_before_the_reset_time() -> None:
    clock = _Clock()
    with respx.mock(base_url=_BASE, assert_all_called=False) as mock:
        client = await _exhausted(mock, clock, "60")
        route = mock.get("/x").mock(return_value=httpx.Response(200, json={}))
        clock.now = _T0 + timedelta(seconds=59)
        with pytest.raises(AdapterError, match="rate limit exhausted"):
            await client._request("GET", "/x")
        assert not route.called
        await client.close()


async def test_requests_resume_once_the_reset_time_has_passed() -> None:
    clock = _Clock()
    with respx.mock(base_url=_BASE) as mock:
        client = await _exhausted(mock, clock, "60")
        mock.get("/x").mock(
            return_value=httpx.Response(200, json={}, headers={"X-RateLimit-Remaining": "4999"})
        )
        clock.now = _T0 + timedelta(seconds=60)
        resp = await client._request("GET", "/x")
        assert resp.status_code == 200
        assert client._ratelimit_remaining == 4999
        await client.close()


async def test_reset_is_anchored_when_the_header_arrived_not_when_read() -> None:
    clock = _Clock()
    with respx.mock(base_url=_BASE) as mock:
        client = await _exhausted(mock, clock, "60")
        clock.now = _T0 + timedelta(hours=1)
        assert client.ratelimit_reset_wallclock == _T0 + timedelta(seconds=60)
        await client.close()


async def test_github_reset_header_is_an_epoch() -> None:
    clock = _Clock()
    reset = _T0 + timedelta(minutes=5)
    with respx.mock(base_url="https://api.github.com", assert_all_called=False) as mock:
        mock.get("/repos/o/r").mock(
            return_value=httpx.Response(
                200,
                json={},
                headers={
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(int(reset.timestamp())),
                },
            )
        )
        client = _GitHubClient(token="t", owner="o", repo="r")
        client._clock = clock
        await client.open()
        assert client.ratelimit_reset_wallclock == reset
        issue = mock.get("/repos/o/r/issues/1").mock(return_value=httpx.Response(200, json={}))
        with pytest.raises(AdapterError, match="rate limit exhausted"):
            await client._request("GET", "/repos/o/r/issues/1")
        clock.now = reset
        await client._request("GET", "/repos/o/r/issues/1")
        assert issue.called
        await client.close()
