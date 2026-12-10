from __future__ import annotations

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.credentials.store import CredentialStore


@pytest.fixture
async def svc(tmp_path):
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    s = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    yield s
    await cache.close()


async def _seed(svc: AggregatorService, title: str):
    return await svc.add_item(title=title)


@pytest.mark.asyncio
async def test_link_items_validates_self_link(svc: AggregatorService) -> None:
    a = await _seed(svc, "A")
    with pytest.raises(ValidationError):
        await svc.link_items(from_item_id=str(a.id), to_item_id=str(a.id))


@pytest.mark.asyncio
async def test_link_items_validates_both_items_exist(svc: AggregatorService) -> None:
    a = await _seed(svc, "A")
    with pytest.raises(NotFoundError):
        await svc.link_items(from_item_id=str(a.id), to_item_id="nonexistent")
    with pytest.raises(NotFoundError):
        await svc.link_items(from_item_id="nonexistent", to_item_id=str(a.id))


@pytest.mark.asyncio
async def test_link_items_idempotent(svc: AggregatorService) -> None:
    a = await _seed(svc, "A")
    b = await _seed(svc, "B")
    await svc.link_items(from_item_id=str(a.id), to_item_id=str(b.id))
    await svc.link_items(from_item_id=str(a.id), to_item_id=str(b.id))
    links = await svc.list_links(str(a.id))
    assert len(links["outgoing"]) == 1


@pytest.mark.asyncio
async def test_list_links_enriches_with_title_and_source(svc: AggregatorService) -> None:
    a = await _seed(svc, "A")
    b = await _seed(svc, "B-target")
    await svc.link_items(from_item_id=str(a.id), to_item_id=str(b.id), link_type="implements")
    links = await svc.list_links(str(a.id))
    assert len(links["outgoing"]) == 1
    entry = links["outgoing"][0]
    assert entry["item_id"] == str(b.id)
    assert entry["item_title"] == "B-target"
    assert entry["item_source"] == "local"
    assert entry["link_type"] == "implements"
    incoming = await svc.list_links(str(b.id))
    assert len(incoming["incoming"]) == 1
    assert incoming["incoming"][0]["item_id"] == str(a.id)


@pytest.mark.asyncio
async def test_unlink_items_returns_true_for_existing_link_false_otherwise(
    svc: AggregatorService,
) -> None:
    a = await _seed(svc, "A")
    b = await _seed(svc, "B")
    await svc.link_items(from_item_id=str(a.id), to_item_id=str(b.id))
    assert (
        await svc.unlink_items(from_item_id=str(a.id), to_item_id=str(b.id), link_type="related_to")
        is True
    )
    assert (
        await svc.unlink_items(from_item_id=str(a.id), to_item_id=str(b.id), link_type="related_to")
        is False
    )


@pytest.mark.asyncio
async def test_a_link_says_whether_it_points_at_a_task_and_whether_that_is_done(
    svc: AggregatorService,
) -> None:
    note = await _seed(svc, "Plan")
    open_task = await svc.add_item(title="Call", is_task=True)
    done_task = await svc.add_item(title="Pay", is_task=True)
    await svc.mark_done(done_task.id)
    for target in (open_task, done_task):
        await svc.link_items(from_item_id=str(note.id), to_item_id=str(target.id))
    other = await _seed(svc, "Other note")
    await svc.link_items(from_item_id=str(other.id), to_item_id=str(note.id))
    links = await svc.list_links(str(note.id))
    kinds = {e["item_title"]: (e["item_is_task"], e["item_done"]) for e in links["outgoing"]}
    assert kinds == {"Call": (True, False), "Pay": (True, True)}
    assert [(e["item_is_task"], e["item_done"]) for e in links["incoming"]] == [(False, False)]
