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
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "abc",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
                headers={"X-RateLimit-Remaining": "449"},
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        assert c.ratelimit_remaining == 449
        await c.close()


async def test_auth_probe_401_raises_config_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(401, json={"error": "Auth required"})
        )
        c = _TodoistClient(token="bad")
        with pytest.raises(ConfigError, match="todoist auth failed"):
            await c.open()


async def test_auth_probe_403_raises_config_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(403, json={"error": "Forbidden"})
        )
        c = _TodoistClient(token="bad")
        with pytest.raises(ConfigError, match="todoist auth failed"):
            await c.open()


async def test_auth_probe_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(503, text="upstream")
        )
        c = _TodoistClient(token="t1")
        with pytest.raises(AdapterError):
            await c.open()


async def test_sync_pull_only_returns_full_response() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        # Second sync call returns a richer response.
        mock.post("/api/v1/sync", name="sync").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t1",
                    "full_sync": False,
                    "items": [{"id": "td-1", "content": "hi"}],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        out = await c.sync(sync_token="*", resource_types=["all"])
        assert out["sync_token"] == "t1"
        assert len(out["items"]) == 1
        await c.close()


async def test_sync_write_translates_command_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        # Server returns 200 but command failed in sync_status.
        mock.post("/api/v1/sync", name="write").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t2",
                    "full_sync": False,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {"cmd-uuid-1": {"error_code": 22, "error": "Project not found"}},
                },
            )
        )
        out = await c.sync(
            commands=[
                {"type": "item_add", "uuid": "cmd-uuid-1", "temp_id": "x", "args": {"content": "t"}}
            ]
        )
        assert out["sync_status"]["cmd-uuid-1"]["error_code"] == 22
        await c.close()


async def test_sync_5xx_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        mock.post("/api/v1/sync", name="bad").mock(return_value=httpx.Response(502))
        with pytest.raises(AdapterError, match="upstream error: 502"):
            await c.sync(sync_token="*")
        await c.close()


async def test_sync_429_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        mock.post("/api/v1/sync", name="rate").mock(return_value=httpx.Response(429))
        with pytest.raises(AdapterError, match="rate limit"):
            await c.sync(sync_token="*")
        await c.close()


async def test_sync_rate_limit_zero_refuses_call() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
                headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999"},
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        with pytest.raises(AdapterError, match="rate limit exhausted"):
            await c.sync(sync_token="*")
        await c.close()


async def test_sync_connection_error_raises_adapter_error() -> None:
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync", name="probe").mock(
            return_value=httpx.Response(
                200,
                json={
                    "sync_token": "t0",
                    "full_sync": True,
                    "items": [],
                    "projects": [],
                    "labels": [],
                    "sections": [],
                    "temp_id_mapping": {},
                    "sync_status": {},
                },
            )
        )
        c = _TodoistClient(token="t1")
        await c.open()
        mock.post("/api/v1/sync", name="boom").mock(side_effect=httpx.ConnectError("boom"))
        with pytest.raises(AdapterError, match="cannot reach Todoist"):
            await c.sync(sync_token="*")
        await c.close()
