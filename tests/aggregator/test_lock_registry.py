"""LockRegistry: a lock per source, created on first use so no lookup can KeyError."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.aggregator.locks import LockRegistry
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local.source import LocalSource
from tests.providers._context import source_context


def test_names_given_up_front_have_locks() -> None:
    registry = LockRegistry(["local", "github"])
    assert "local" in registry and "github" in registry and len(registry) == 2


def test_an_unknown_name_gets_a_lock_instead_of_a_key_error() -> None:
    registry = LockRegistry(["local"])
    assert "notion" not in registry
    first = registry["notion"]
    assert isinstance(first, asyncio.Lock) and "notion" in registry


def test_the_same_name_always_returns_the_same_lock() -> None:
    registry = LockRegistry()
    assert registry["a"] is registry["a"]
    assert registry["a"] is not registry["b"]


def test_a_lock_can_be_replaced() -> None:
    registry = LockRegistry(["a"])
    replacement = asyncio.Lock()
    registry["a"] = replacement
    assert registry["a"] is replacement


async def test_one_name_is_exclusive_and_two_names_are_independent() -> None:
    registry = LockRegistry()
    async with registry["a"]:
        assert registry["a"].locked() and not registry["b"].locked()
        async with registry["b"]:
            assert registry["b"].locked()
    assert not registry["a"].locked()


@pytest_asyncio.fixture
async def svc(tmp_path: Path) -> AsyncIterator[AggregatorService]:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    store = CredentialStore(cache=cache, master_key="k")
    local = await LocalSource.from_context(source_context(cache, "local", Settings(), creds={}))
    service = AggregatorService(
        cache=cache,
        sources={"local": local},
        settings=Settings(sqlite_path=tmp_path / "u.db"),
        credential_store=store,
    )
    try:
        yield service
    finally:
        await cache.close()


async def test_the_service_serialises_writes_for_a_source_added_after_startup(
    svc: AggregatorService,
) -> None:
    svc._sources["late"] = svc._sources["local"]  # a source that was not enabled at startup
    assert "late" not in svc._locks
    async with svc._locks["late"]:
        assert svc._locks["late"].locked()
