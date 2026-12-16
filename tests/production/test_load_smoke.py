"""Small load smoke test (production-deployment-plan P23).

Seeds several thousand items and checks that pages stay fast and counts stay exact at a size
that used to hit the 5,000/10,000-row scan caps. Thresholds are generous; they catch a return
to scan-everything behaviour, not small slowdowns.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from veloce import TestClient

from notesmcp.services.pagination import offset_cursor, query_fingerprint

ITEMS = 6000
PAGE_BUDGET_SECS = 5.0


@pytest.fixture
def loaded(client: TestClient) -> TestClient:
    svc = client.app.state.service

    async def seed() -> None:
        conn = svc.cache._require_conn()
        await conn.execute("BEGIN")
        await conn.execute("INSERT INTO tags (id, name) VALUES ('t1', 'big')")
        await conn.execute(
            "INSERT INTO projects (id, name, source, created_at, updated_at) "
            "VALUES ('p1', 'Big project', 'local', '2026-01-01', '2026-01-01')"
        )
        rows = [
            (
                f"L{i:06d}",
                "local",
                f"L{i:06d}",
                f"load item {i} needle" if i % 50 == 0 else f"load item {i}",
                int(i % 3 == 0),
                "p1" if i % 2 == 0 else None,
                "2026-01-01T00:00:00+00:00",
            )
            for i in range(ITEMS)
        ]
        await conn.executemany(
            "INSERT INTO items (id, source, external_id, title, is_task, project_id, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(*r, r[6]) for r in rows],
        )
        await conn.executemany(
            "INSERT INTO item_tags (item_id, tag_id) VALUES (?, 't1')", [(r[0],) for r in rows]
        )
        await conn.execute("COMMIT")

    asyncio.run(seed())
    return client


def _timed(client: TestClient, path: str) -> tuple[float, int, str]:
    started = time.monotonic()
    response = client.get(path)
    return time.monotonic() - started, response.status_code, response.text


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/queries/stats",
        "/api/ui/tasks/view",
        "/api/ui/today/view",
        "/api/v1/graph",
        "/api/ui/nav/counts",
    ],
)
def test_pages_render_quickly_with_thousands_of_items(loaded: TestClient, path: str) -> None:
    elapsed, status, _ = _timed(loaded, path)
    assert status == 200
    assert elapsed < PAGE_BUDGET_SECS, f"{path} took {elapsed:.1f}s"


def test_counts_stay_exact_past_the_old_scan_caps(loaded: TestClient) -> None:
    stats = loaded.get("/api/v1/queries/stats").json()
    assert stats["total"] == ITEMS
    assert ITEMS // 2 in {p["total"] for p in stats["by_project"].values()}
    assert (
        loaded.get("/api/ui/nav/counts").json()["tasks"]
        + loaded.get("/api/ui/nav/counts").json()["notes"]
        == ITEMS
    )


def test_deep_search_pages_cost_the_same_as_the_first(loaded: TestClient) -> None:
    headers = {"X-Requested-With": "NotesMCP"}
    first = time.monotonic()
    loaded.get("/api/v1/queries/find-items?q=needle&limit=10", headers=headers)
    first = time.monotonic() - first
    cursor = offset_cursor(100, query_fingerprint("search", "needle", None, "best"))
    deep = time.monotonic()
    body = loaded.get(
        f"/api/v1/queries/find-items?q=needle&limit=10&cursor={cursor}", headers=headers
    ).json()
    deep = time.monotonic() - deep
    assert len(body["items"]) == 10 and body["next_cursor"] is not None
    assert deep < max(first * 5, 0.5)


async def test_concurrent_requests_against_a_live_server_all_succeed() -> None:
    import httpx
    from veloce import LiveServer

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    svc = await _build_aggregator()
    conn = svc.cache._require_conn()
    await conn.execute("BEGIN")
    await conn.executemany(
        "INSERT INTO items (id, source, external_id, title, created_at, updated_at) "
        "VALUES (?, 'local', ?, ?, '2026-01-01', '2026-01-01')",
        [(f"C{i:05d}", f"C{i:05d}", f"item {i}") for i in range(3000)],
    )
    await conn.execute("COMMIT")
    paths = [
        "/api/v1/queries/stats",
        "/api/ui/tasks/view",
        "/api/ui/today/view",
        "/api/ui/nav/counts",
        "/healthz",
        "/readyz",
    ] * 5
    async with (
        LiveServer(create_app(service=svc)) as server,
        httpx.AsyncClient(base_url=f"http://{server.authority}", timeout=30) as http,
    ):
        started = time.monotonic()
        responses = await asyncio.gather(*[http.get(p) for p in paths])
        elapsed = time.monotonic() - started
    assert [r.status_code for r in responses] == [200] * len(paths)
    assert elapsed < 20, f"{len(paths)} concurrent requests took {elapsed:.1f}s"
