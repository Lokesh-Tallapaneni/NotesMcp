"""Tests for _TodoistClient (auth probe + sync method)."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.todoist.client import _TodoistClient
from notesmcp.core.errors import AdapterError, ConfigError

pytestmark = pytest.mark.asyncio


async def test_open_close_with_auth_probe_ok() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={"sync_token": "abc", "full_sync": True, "items": [],
                      "projects": [], "labels": [], "sections": [],
                      "temp_id_mapping": {}, "sync_status": {}},
                headers={"X-RateLimit-Remaining": "449"},
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        assert c.ratelimit_remaining == 449
        await c.close()


async def test_auth_probe_401_raises_config_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(401, json={"error": "Auth required"})
        )
        c = _TodoistClient(token="bad")
        with pytest.raises(ConfigError, match="todoist auth failed"):
            await c.open()


async def test_auth_probe_403_raises_config_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(403, json={"error": "Forbidden"})
        )
        c = _TodoistClient(token="bad")
        with pytest.raises(ConfigError, match="todoist auth failed"):
            await c.open()


async def test_auth_probe_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/sync/v9/sync", name="probe").mock(
            return_value=httpx.Response(503, text="upstream")
        )
        c = _TodoistClient(token="t1")
        with pytest.raises(AdapterError):
            await c.open()
