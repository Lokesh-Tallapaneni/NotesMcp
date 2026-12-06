"""Reproductions for production-deployment-plan P25, P28, P29 (search honesty, scope, paging)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from notesmcp.aggregator.provider import SourceStatus
from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.models import ItemQuery
from notesmcp.services.pagination import offset_cursor, query_fingerprint
from tests.aggregator.test_service import _NoopSource

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
async def cache():
    c = UnifiedCache(path=":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _seed_needles(cache: UnifiedCache, count: int, **extra: object) -> None:
    for i in range(count):
        await cache.upsert_item(
            id=f"n{i:04d}", source="local", external_id=None, title=f"needle {i}", **extra
        )


async def test_p29_search_pages_in_sql_without_overlap(cache: UnifiedCache) -> None:
    await _seed_needles(cache, 30)
    first = await cache.search_item_rows("needle", limit=10, offset=0)
    second = await cache.search_item_rows("needle", limit=10, offset=10)
    third = await cache.search_item_rows("needle", limit=10, offset=20)
    ids = [r["id"] for r in (*first, *second, *third)]
    assert len(ids) == 30 and len(set(ids)) == 30
    assert await cache.search_item_rows("needle", limit=10, offset=30) == []


async def test_p29_snippet_search_pages_in_sql(cache: UnifiedCache) -> None:
    await _seed_needles(cache, 12)
    page = await cache.search_items_with_snippets("needle", limit=5, offset=10)
    assert len(page) == 2


def test_p29_route_does_not_overfetch_earlier_pages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = client.app.state.service.cache
    seen: list[tuple[int, int]] = []
    real = cache.search_items_with_snippets

    async def spy(text, *, limit=50, offset=0, source=None, filters=None):  # type: ignore[no-untyped-def]
        seen.append((limit, offset))
        return await real(text, limit=limit, offset=offset, source=source, filters=filters)

    monkeypatch.setattr(cache, "search_items_with_snippets", spy)
    cursor = offset_cursor(400, query_fingerprint("search", "x", None))
    client.get(f"/api/v1/queries/find-items?text=x&limit=10&cursor={cursor}", headers=HEADERS)
    assert seen == [(11, 400)]


async def test_p28_search_filters_respect_scope(cache: UnifiedCache) -> None:
    await cache.upsert_item(
        id="open", source="local", external_id=None, title="needle open", is_task=True
    )
    await cache.upsert_item(
        id="done", source="local", external_id=None, title="needle done", is_task=True, done=True
    )
    await cache.upsert_item(id="note", source="local", external_id=None, title="needle note")
    only_open_tasks = ItemQuery(is_task=True, done=False)
    rows = await cache.search_item_rows("needle", limit=10, filters=only_open_tasks)
    assert [r["id"] for r in rows] == ["open"]
    assert {r["id"] for r in await cache.search_item_rows("needle", limit=10)} == {
        "open",
        "done",
        "note",
    }


def test_p28_search_filters_narrow_the_matches(client: TestClient) -> None:
    for title, task in (("needle task", True), ("needle note", False)):
        client.post("/api/v1/items", json={"title": title, "is_task": task}, headers=HEADERS)
    both = client.get("/api/v1/queries/find-items?text=needle", headers=HEADERS).json()["items"]
    assert {i["title"] for i in both} == {"needle task", "needle note"}
    mine = client.get(
        "/api/v1/queries/find-items?text=needle%20assigned:me", headers=HEADERS
    ).json()["items"]
    assert mine == []


def test_p25_search_says_which_sources_were_searched(client: TestClient) -> None:
    body = client.get("/api/v1/queries/find-items?text=anything", headers=HEADERS).json()
    assert body["searched_sources"] == [
        {"name": "local", "state": "ok", "last_sync_age_secs": None}
    ]


def test_p25_search_flags_failing_and_stale_sources() -> None:
    from notesmcp.aggregator.registry import build_sources  # noqa: F401  (import order)
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore
    from notesmcp.web.app import create_app

    class Broken(_NoopSource):
        async def sync_status(self) -> SourceStatus:
            return SourceStatus(
                name=self.name,
                last_sync_at=datetime.now(UTC) - timedelta(hours=3),
                items_cached=4,
                ratelimit_remaining=None,
                ratelimit_resets_at=None,
                last_error="boom",
                next_retry_after=None,
            )

    async def build() -> AggregatorService:
        c = UnifiedCache(path=":memory:")
        await c.open()
        await c.migrate()
        return AggregatorService(
            cache=c,
            sources={"local": _NoopSource("local", is_remote=False), "github": Broken("github")},
            settings=Settings(),
            credential_store=CredentialStore(cache=c, master_key=None),
        )

    client = TestClient(create_app(service=asyncio.run(build())))
    body = client.get("/api/v1/queries/find-items?text=x", headers=HEADERS).json()
    by_name = {s["name"]: s for s in body["searched_sources"]}
    assert by_name["github"]["state"] == "failing"
    assert by_name["github"]["last_sync_age_secs"] >= 3 * 3600 - 5
    assert by_name["local"]["state"] == "ok"
