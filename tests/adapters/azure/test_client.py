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
