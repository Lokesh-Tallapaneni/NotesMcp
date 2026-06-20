from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import CycleError
from notesmcp.core.ids import ItemId
from notesmcp.credentials.store import CredentialStore


async def _make_svc(tmp_path) -> AggregatorService:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    return AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )


async def _seed(svc: AggregatorService, item_id: str) -> None:
    await svc._cache.upsert_item(
        id=item_id,
        source="local",
        external_id=None,
        title=item_id,
        body="",
        is_task=True,
        done=False,
        assigned_to_me=False,
    )


@pytest.mark.asyncio
async def test_add_dependency_self_loop_raises_cycle_error(tmp_path) -> None:
    svc = await _make_svc(tmp_path)
    try:
        await _seed(svc, "A")
        with pytest.raises(CycleError):
            await svc.add_dependency(ItemId("A"), ItemId("A"))
    finally:
        await svc._cache.close()


@pytest.mark.asyncio
async def test_add_dependency_two_node_cycle_raises_cycle_error(tmp_path) -> None:
    svc = await _make_svc(tmp_path)
    try:
        await _seed(svc, "A")
        await _seed(svc, "B")
        await svc.add_dependency(ItemId("A"), ItemId("B"))
        with pytest.raises(CycleError):
            await svc.add_dependency(ItemId("B"), ItemId("A"))
    finally:
        await svc._cache.close()


@pytest.mark.asyncio
async def test_add_dependency_linear_chain_allowed(tmp_path) -> None:
    svc = await _make_svc(tmp_path)
    try:
        await _seed(svc, "A")
        await _seed(svc, "B")
        await _seed(svc, "C")
        await svc.add_dependency(ItemId("A"), ItemId("B"))
        await svc.add_dependency(ItemId("B"), ItemId("C"))
        blockers = await svc._cache.list_blockers(item_id="C")
        assert blockers == ["B"]
    finally:
        await svc._cache.close()
