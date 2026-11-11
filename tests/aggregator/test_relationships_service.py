from __future__ import annotations

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import LinkType
from notesmcp.credentials.store import CredentialStore


@pytest.fixture
async def svc(tmp_path) -> AggregatorService:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    service = AggregatorService(
        cache=cache,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=cache, master_key=None),
    )
    yield service
    await cache.close()


async def _item(
    svc: AggregatorService, item_id: str, title: str = "", source: str = "local"
) -> None:
    await svc._cache.upsert_item(
        id=item_id,
        source=source,
        external_id=None if source == "local" else item_id,
        title=title or item_id,
        is_task=True,
    )


async def test_set_parent_and_children(svc: AggregatorService) -> None:
    await _item(svc, "epic")
    await _item(svc, "child")
    await svc.set_parent(ItemId("child"), ItemId("epic"))
    rels = await svc.item_relationships(ItemId("epic"))
    assert [c.id for c, _ in rels.children] == ["child"]
    assert (await svc.item_relationships(ItemId("child"))).ancestors[0].id == "epic"
    child_item = (await svc.get_item(ItemId("child"))).item
    assert child_item.parent_id == "epic"


async def test_set_parent_none_clears(svc: AggregatorService) -> None:
    await _item(svc, "epic")
    await _item(svc, "child")
    await svc.set_parent(ItemId("child"), ItemId("epic"))
    await svc.set_parent(ItemId("child"), None)
    assert (await svc.get_item(ItemId("child"))).item.parent_id is None


async def test_set_parent_rejects_self_and_cycles(svc: AggregatorService) -> None:
    for name in ("a", "b", "c"):
        await _item(svc, name)
    await svc.set_parent(ItemId("b"), ItemId("a"))
    await svc.set_parent(ItemId("c"), ItemId("b"))
    with pytest.raises(ValidationError):
        await svc.set_parent(ItemId("a"), ItemId("a"))
    with pytest.raises(ValidationError):
        await svc.set_parent(ItemId("a"), ItemId("c"))


async def test_set_parent_unknown_items_raise_not_found(svc: AggregatorService) -> None:
    await _item(svc, "a")
    with pytest.raises(NotFoundError):
        await svc.set_parent(ItemId("a"), ItemId("ghost"))
    with pytest.raises(NotFoundError):
        await svc.set_parent(ItemId("ghost"), None)


async def test_placeholder_is_hidden_from_lists_and_cleared_by_real_sync(
    svc: AggregatorService,
) -> None:
    placeholder_id = await svc._cache.ensure_placeholder(
        id="ph", source="azure", external_id="900", title="Azure #900", external_url="http://x/900"
    )
    assert placeholder_id == "ph"
    assert await svc.find_items() == []
    assert await svc.search("Azure") == []
    again = await svc._cache.ensure_placeholder(
        id="other", source="azure", external_id="900", title="Azure #900", external_url=None
    )
    assert again == "ph"
    await svc._cache.upsert_item(
        id="ph", source="azure", external_id="900", title="Real epic", is_task=True
    )
    items = await svc.find_items()
    assert [i.title for i in items] == ["Real epic"]
    assert items[0].is_placeholder is False


async def test_resync_replaces_provider_edges_but_keeps_user_edges(svc: AggregatorService) -> None:
    for name in ("t", "user_blocker", "old_provider", "new_provider"):
        await _item(svc, name)
    await svc._cache.add_dependency(blocker_id="user_blocker", blocked_id="t")
    await svc._cache.replace_origin_dependencies(
        item_id="t",
        blocker_ids=frozenset({"old_provider"}),
        blocked_ids=frozenset(),
        origin="azure",
    )
    await svc._cache.replace_origin_dependencies(
        item_id="t",
        blocker_ids=frozenset({"new_provider"}),
        blocked_ids=frozenset(),
        origin="azure",
    )
    assert sorted(await svc._cache.list_blockers(item_id="t")) == ["new_provider", "user_blocker"]


async def test_provider_dependency_that_closes_a_cycle_is_skipped(svc: AggregatorService) -> None:
    await _item(svc, "a")
    await _item(svc, "b")
    await svc._cache.add_dependency(blocker_id="a", blocked_id="b")
    await svc._cache.replace_origin_dependencies(
        item_id="a", blocker_ids=frozenset({"b"}), blocked_ids=frozenset(), origin="azure"
    )
    assert await svc._cache.list_blockers(item_id="a") == []


async def test_resync_replaces_provider_links_but_keeps_user_links(svc: AggregatorService) -> None:
    from datetime import UTC, datetime

    for name in ("a", "b", "c"):
        await _item(svc, name)
    now = datetime.now(UTC)
    await svc.link_items(from_item_id="a", to_item_id="c", link_type=LinkType.RELATED_TO)
    await svc._cache.replace_origin_links(
        from_item_id="a", links=frozenset({("b", LinkType.RELATED_TO)}), origin="azure", now=now
    )
    await svc._cache.replace_origin_links(
        from_item_id="a", links=frozenset(), origin="azure", now=now
    )
    remaining = {row["to_item_id"] for row in await svc._cache.list_links_from("a")}
    assert remaining == {"c"}


async def test_item_relationships_explains_root_blockers(svc: AggregatorService) -> None:
    for name in ("root", "mid", "target"):
        await _item(svc, name)
    await svc.add_dependency(ItemId("root"), ItemId("mid"))
    await svc.add_dependency(ItemId("mid"), ItemId("target"))
    rels = await svc.item_relationships(ItemId("target"))
    assert [n.id for n in rels.waits_on] == ["mid"]
    assert [n.id for n in rels.root_blockers] == ["root"]
    assert rels.is_blocked is True
    assert [n.id for n in (await svc.item_relationships(ItemId("root"))).holds_up] == ["mid"]
