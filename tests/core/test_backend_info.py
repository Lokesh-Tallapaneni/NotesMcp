from __future__ import annotations

import asyncio

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.ports import BackendInfo
from notesmcp.core.services import ItemService
from tests.core.fake_adapter import FakeAdapter


def test_backend_info_is_typed_dict_keys() -> None:
    expected = {"backend", "identity", "is_remote"}
    assert set(BackendInfo.__annotations__) == expected


def test_fake_adapter_returns_backend_info() -> None:
    async def _go() -> BackendInfo:
        a = FakeAdapter()
        await a.open()
        await a.migrate()
        return await a.backend_info()

    info = asyncio.run(_go())
    assert info["backend"] == "fake"
    assert info["is_remote"] is False
    assert isinstance(info["identity"], dict)


def test_item_service_backend_info_delegates_to_adapter() -> None:
    async def _go() -> BackendInfo:
        a = FakeAdapter()
        await a.open()
        await a.migrate()
        svc = ItemService(adapter=a)
        return await svc.backend_info()

    info = asyncio.run(_go())
    assert info["backend"] == "fake"
    assert info["is_remote"] is False
    assert isinstance(info["identity"], dict)


def test_item_service_sync_delegates_to_adapter() -> None:
    """ItemService.sync() passes through to the adapter's sync()."""
    sync_called = False

    class _TrackingAdapter(FakeAdapter):
        async def sync(self) -> None:
            nonlocal sync_called
            sync_called = True

    async def _go() -> None:
        a = _TrackingAdapter()
        await a.open()
        await a.migrate()
        svc = ItemService(adapter=a)
        await svc.sync()

    asyncio.run(_go())
    assert sync_called is True


def test_item_service_sync_status_delegates_to_adapter() -> None:
    """ItemService.sync_status() passes through to adapter's sync_status()."""
    sentinel: dict[str, object] = {"last_sync_at": None, "ratelimit_remaining": 99}

    class _RemoteAdapter(FakeAdapter):
        async def sync_status(self) -> dict[str, object]:
            return sentinel

    async def _go() -> dict[str, object]:
        a = _RemoteAdapter()
        await a.open()
        await a.migrate()
        svc = ItemService(adapter=a)
        return await svc.sync_status()

    result = asyncio.run(_go())
    assert result is sentinel


def test_item_service_sync_status_raises_for_local_adapter() -> None:
    """ItemService.sync_status() raises ValidationError when the adapter has no sync_status."""

    async def _go() -> None:
        a = FakeAdapter()  # no sync_status method
        await a.open()
        await a.migrate()
        svc = ItemService(adapter=a)
        await svc.sync_status()

    with pytest.raises(ValidationError, match="sync_status"):
        asyncio.run(_go())
