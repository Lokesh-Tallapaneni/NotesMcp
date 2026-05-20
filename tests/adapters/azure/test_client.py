"""Tests for _AzureClient (auth probe)."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.azure.client import _AzureClient
from notesmcp.core.errors import AdapterError, ConfigError

pytestmark = pytest.mark.asyncio

_BASE = "https://dev.azure.com/myorg/myproj/_apis"


async def test_open_close_auth_probe_ok() -> None:
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(
                200, json={"value": []},
                headers={"X-RateLimit-Remaining": "200"},
            )
        )
        c = _AzureClient(org="myorg", project="myproj", token="pat")
        await c.open()
        assert c.ratelimit_remaining == 200
        await c.close()


async def test_auth_probe_401_raises_config_error() -> None:
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(401, text="sign in")
        )
        c = _AzureClient(org="myorg", project="myproj", token="bad")
        with pytest.raises(ConfigError, match="azure auth failed"):
            await c.open()


async def test_auth_probe_404_raises_config_error() -> None:
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(404, json={"message": "not found"})
        )
        c = _AzureClient(org="myorg", project="myproj", token="pat")
        with pytest.raises(ConfigError, match="org/project not found"):
            await c.open()


async def test_auth_probe_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(503, text="down")
        )
        c = _AzureClient(org="myorg", project="myproj", token="pat")
        with pytest.raises(AdapterError):
            await c.open()


# ---------------------------------------------------------------------------
# Helpers shared by the request-helper tests
# ---------------------------------------------------------------------------

def _opened_client(mock: respx.MockRouter) -> _AzureClient:
    """Register auth probe and return an un-opened client; caller must await open()."""
    mock.get("/wit/fields", name="probe").mock(
        return_value=httpx.Response(
            200, json={"value": []},
            headers={"X-RateLimit-Remaining": "500"},
        )
    )
    return _AzureClient(org="myorg", project="myproj", token="pat")


# ---------------------------------------------------------------------------
# get — sends api-version, returns response
# ---------------------------------------------------------------------------

async def test_get_sends_api_version() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.get("/wit/workitems", name="wi").mock(
            return_value=httpx.Response(200, json={"value": [{"id": 1}]})
        )
        await c.open()
        resp = await c.get("/wit/workitems", params={"ids": "1"})
        assert resp.status_code == 200
        assert "api-version" in mock["wi"].calls[0].request.url.params


# ---------------------------------------------------------------------------
# post_patch — sets Content-Type application/json-patch+json
# ---------------------------------------------------------------------------

async def test_post_patch_content_type() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.post("/wit/workItems/$Task", name="create").mock(
            return_value=httpx.Response(200, json={"id": 42})
        )
        await c.open()
        ops = [{"op": "add", "path": "/fields/System.Title", "value": "Hello"}]
        resp = await c.post_patch("/wit/workItems/$Task", ops=ops)
        assert resp.status_code == 200
        ct = mock["create"].calls[0].request.headers["Content-Type"]
        assert ct == "application/json-patch+json"


# ---------------------------------------------------------------------------
# 5xx → AdapterError
# ---------------------------------------------------------------------------

async def test_request_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.get("/wit/workitems", name="wi").mock(
            return_value=httpx.Response(503, text="down")
        )
        await c.open()
        with pytest.raises(AdapterError, match="upstream error"):
            await c.get("/wit/workitems")


# ---------------------------------------------------------------------------
# 429 → AdapterError
# ---------------------------------------------------------------------------

async def test_request_429_raises_adapter_error() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.get("/wit/workitems", name="wi").mock(
            return_value=httpx.Response(429, text="slow down")
        )
        await c.open()
        with pytest.raises(AdapterError, match="429"):
            await c.get("/wit/workitems")


# ---------------------------------------------------------------------------
# Rate-limit-zero guard
# ---------------------------------------------------------------------------

async def test_rate_limit_zero_refuses_request() -> None:
    with respx.mock(base_url=_BASE) as mock:
        mock.get("/wit/fields", name="probe").mock(
            return_value=httpx.Response(
                200, json={"value": []},
                headers={"X-RateLimit-Remaining": "0"},
            )
        )
        c = _AzureClient(org="myorg", project="myproj", token="pat")
        await c.open()
        with pytest.raises(AdapterError, match="exhausted"):
            await c.get("/wit/workitems")


# ---------------------------------------------------------------------------
# wiql — returns IDs from workItems list
# ---------------------------------------------------------------------------

async def test_wiql_returns_ids() -> None:
    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.post("/wit/wiql", name="wiql").mock(
            return_value=httpx.Response(
                200,
                json={"workItems": [{"id": 10}, {"id": 20}, {"id": 30}]},
            )
        )
        await c.open()
        ids = await c.wiql("SELECT [System.Id] FROM WorkItems")
        assert ids == [10, 20, 30]


# ---------------------------------------------------------------------------
# get_work_items — batches >200 ids into two requests
# ---------------------------------------------------------------------------

async def test_get_work_items_batches_over_200() -> None:
    call_count = 0

    def _side_effect(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(200, json={"value": [{"id": 1}]})

    with respx.mock(base_url=_BASE) as mock:
        c = _opened_client(mock)
        mock.get("/wit/workitems", name="wi").mock(side_effect=_side_effect)
        await c.open()
        ids = list(range(1, 251))  # 250 ids → 2 chunks
        results = await c.get_work_items(ids)
        assert call_count == 2
        assert len(results) == 2  # one item per chunk response
