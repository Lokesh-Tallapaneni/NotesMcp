"""Reproductions for production-deployment-plan findings P13, P14, P15, P24.

Each test fails on the pre-fix code and passes after the fix.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.sources.local.source import LocalSource
from tests.providers._context import source_context

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
async def cache(tmp_path):
    c = UnifiedCache(path=":memory:")
    await c.open()
    await c.migrate()
    yield c
    await c.close()


async def _seed(cache: UnifiedCache, count: int, *, assigned: bool = False, source: str = "local"):
    for i in range(count):
        await cache.upsert_item(
            id=f"{source}{i:05d}",
            source=source,
            external_id=None if source == "local" else f"ext{i}",
            title=f"Item {i}",
            is_task=True,
            assigned_to_me=assigned,
        )


async def test_p13_source_item_counts_are_exact_above_100(cache: UnifiedCache) -> None:
    await _seed(cache, 150)
    status = await LocalSource(source_context(cache, "local")).sync_status()
    assert status.items_cached == 150


async def test_p13_count_items_does_not_load_rows(cache: UnifiedCache) -> None:
    await _seed(cache, 7)
    await _seed(cache, 3, source="github")
    assert await cache.count_items(source="local") == 7
    assert await cache.count_items(source="github") == 3
    assert await cache.count_items() == 10


async def test_p14_find_assigned_to_me_returns_all(tmp_path) -> None:
    c = UnifiedCache(path=":memory:")
    await c.open()
    await c.migrate()
    await _seed(c, 150, assigned=True, source="github")
    svc = AggregatorService(
        cache=c,
        sources={},
        settings=Settings(),
        credential_store=CredentialStore(cache=c, master_key=None),
    )
    try:
        assert len(await svc.find_assigned_to_me()) == 150
    finally:
        await c.close()


async def _bulk_insert(cache: UnifiedCache, count: int, tag_id: str) -> None:
    """Insert ``count`` tagged items in one transaction (the repro needs more than the old caps)."""
    conn = cache._require_conn()
    await conn.execute("INSERT INTO tags (id, name) VALUES (?, ?)", (tag_id, "bulk"))
    rows = [
        (f"b{i:06d}", "local", f"b{i:06d}", f"Bulk {i}", "2026-01-01T00:00:00+00:00")
        for i in range(count)
    ]
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(a, b, c, d, e, e) for a, b, c, d, e in rows],
    )
    await conn.executemany(
        "INSERT INTO item_tags (item_id, tag_id) VALUES (?, ?)", [(r[0], tag_id) for r in rows]
    )


def test_p15_tag_counts_are_exact_beyond_the_old_scan_cap(client: TestClient) -> None:
    import asyncio

    svc = client.app.state.service
    asyncio.run(_bulk_insert(svc.cache, 5200, "tag-bulk"))
    tags = client.get("/api/v1/tags").json()["items"]
    assert [t["item_count"] for t in tags if t["name"]][:1] == [5200]


def test_p15_project_counts_are_exact_beyond_the_old_scan_cap(client: TestClient) -> None:
    import asyncio

    svc = client.app.state.service

    async def seed() -> None:
        conn = svc.cache._require_conn()
        await conn.execute(
            "INSERT INTO projects (id, name, source, created_at, updated_at) "
            "VALUES ('p1', 'Big', 'local', '2026-01-01', '2026-01-01')"
        )
        await conn.executemany(
            "INSERT INTO items "
            "(id, source, external_id, title, project_id, created_at, updated_at) "
            "VALUES (?, 'local', ?, 't', 'p1', '2026-01-01', '2026-01-01')",
            [(f"q{i:06d}", f"q{i:06d}") for i in range(5200)],
        )

    asyncio.run(seed())
    by_project = client.get("/api/v1/queries/stats").json()["by_project"]
    assert by_project["p1"]["total"] == 5200


def test_p24_search_page_round_trips_special_characters_without_injecting_markup(
    client: TestClient,
) -> None:
    query = 'a&b #x +y=z "q" <script>'
    page = client.get("/search", params={"q": query}).text
    assert 'value="a&amp;b #x +y=z &#34;q&#34; &lt;script&gt;"' in page
    assert "<script>" not in page.split('id="q"')[1].split("</form>")[0]


def test_p24_cmdk_run_link_round_trips_special_characters(client: TestClient) -> None:
    query = "due:today a&b #x"
    items = client.get("/api/ui/palette", params={"q": query}).json()["items"]
    run = next(i for i in items if i["kind"] == "run")
    parsed = parse_qs(urlparse(run["href"]).query)
    assert parsed["q"] == [query]
