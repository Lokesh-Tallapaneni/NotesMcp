"""Reproductions for production-deployment-plan P6: silent overwrites between agents."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConflictError
from notesmcp.credentials.store import CredentialStore

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
async def svc() -> AggregatorService:
    cache = UnifiedCache(path=":memory:")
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


async def test_p6_concurrent_edits_to_different_fields_both_survive(svc: AggregatorService) -> None:
    item = await svc.add_item(title="original", body="original body")
    await asyncio.gather(
        svc.update_item(item.id, title="agent A title"),
        svc.update_item(item.id, body="agent B body"),
    )
    final = (await svc.get_item(item.id)).item
    assert (final.title, final.body) == ("agent A title", "agent B body")


async def test_p6_many_concurrent_edits_never_lose_a_field(svc: AggregatorService) -> None:
    item = await svc.add_item(title="t", body="b")
    await asyncio.gather(
        svc.update_item(item.id, title="T1"),
        svc.set_body(item.id, "B1"),
        svc.update_item(item.id, is_task=True),
    )
    final = (await svc.get_item(item.id)).item
    assert (final.title, final.body, final.is_task) == ("T1", "B1", True)


async def test_p6_stale_expected_updated_at_is_a_conflict(svc: AggregatorService) -> None:
    item = await svc.add_item(title="t", body="b")
    first = await svc.update_item(item.id, title="seen by A")
    await svc.update_item(item.id, title="changed by B")
    with pytest.raises(ConflictError, match="changed"):
        await svc.update_item(item.id, body="A's edit", expected_updated_at=first.updated_at)
    assert (await svc.get_item(item.id)).item.title == "changed by B"


async def test_p6_matching_expected_updated_at_succeeds(svc: AggregatorService) -> None:
    item = await svc.add_item(title="t", body="b")
    current = (await svc.get_item(item.id)).item
    updated = await svc.update_item(item.id, body="ok", expected_updated_at=current.updated_at)
    assert updated.body == "ok"


async def test_p6_idempotency_key_returns_the_same_item(svc: AggregatorService) -> None:
    a = await svc.add_item(title="once", idempotency_key="call-1")
    b = await svc.add_item(title="once", idempotency_key="call-1")
    c = await svc.add_item(title="other", idempotency_key="call-2")
    assert a.id == b.id and a.id != c.id
    assert len(await svc.find_items()) == 2


async def test_p6_concurrent_retries_with_one_key_create_one_item(svc: AggregatorService) -> None:
    results = await asyncio.gather(
        *[svc.add_item(title="retry", idempotency_key="same") for _ in range(5)]
    )
    assert len({r.id for r in results}) == 1
    assert len(await svc.find_items()) == 1


def test_p6_http_conflict_is_409_and_idempotent_create_is_stable(client: TestClient) -> None:
    created = client.post(
        "/api/v1/items", json={"title": "x", "idempotency_key": "k1"}, headers=HEADERS
    ).json()
    again = client.post(
        "/api/v1/items", json={"title": "x", "idempotency_key": "k1"}, headers=HEADERS
    ).json()
    assert created["id"] == again["id"]
    stale = "2000-01-01T00:00:00+00:00"
    r = client.patch(
        f"/api/v1/items/{created['id']}",
        json={"body": "late", "expected_updated_at": stale},
        headers=HEADERS,
    )
    assert r.status_code == 409, r.text
