"""Regression: _sync_issues prefetches the tag map once instead of per-label."""

from __future__ import annotations

import httpx
import pytest
import respx

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.models import ItemQuery

pytestmark = pytest.mark.asyncio


def _issue(number: int, label_names: list[str]) -> dict:
    return {
        "number": number,
        "title": f"issue {number}",
        "body": "",
        "state": "open",
        "closed_at": None,
        "labels": [{"id": 1000 + i, "name": n} for i, n in enumerate(label_names)],
        "milestone": None,
        "created_at": "2026-05-18T12:00:00Z",
        "updated_at": "2026-05-18T12:00:00Z",
    }


async def test_sync_prefetches_tag_map_once(
    adapter: GitHubAdapter,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tag lookups for issue labels must come from a single prefetch, not N+1 SELECTs."""
    labels = [{"id": i + 1, "name": f"tag-{i}"} for i in range(5)]
    respx_mock.get("/repos/o/r/labels", params={"per_page": "100"}, name="L").mock(
        return_value=httpx.Response(200, json=labels)
    )
    respx_mock.get(
        "/repos/o/r/milestones",
        params={"state": "all", "per_page": "100"},
        name="M",
    ).mock(return_value=httpx.Response(200, json=[]))
    issues = [
        _issue(1, ["tag-0", "tag-1", "tag-2"]),
        _issue(2, ["tag-1", "tag-3"]),
        _issue(3, ["tag-0", "tag-4"]),
    ]
    respx_mock.get(
        "/repos/o/r/issues",
        params={"state": "all", "per_page": "100"},
        name="I",
    ).mock(return_value=httpx.Response(200, json=issues))

    list_tag_calls = 0
    get_tag_id_calls = 0
    original_list = adapter._cache.list_tag_rows
    original_get_id = adapter._cache.get_tag_id_by_name

    async def counted_list_tag_rows() -> list[dict]:
        nonlocal list_tag_calls
        list_tag_calls += 1
        return await original_list()

    async def counted_get_tag_id_by_name(name: str) -> str | None:
        nonlocal get_tag_id_calls
        get_tag_id_calls += 1
        return await original_get_id(name)

    monkeypatch.setattr(adapter._cache, "list_tag_rows", counted_list_tag_rows)
    monkeypatch.setattr(adapter._cache, "get_tag_id_by_name", counted_get_tag_id_by_name)

    await adapter.sync()

    # One prefetch in _sync_issues. The label-sync path uses get_tag_id_by_name.
    assert list_tag_calls == 1
    # Confirm we did NOT fall back to per-label lookups during issue ingest.
    # Only _sync_labels' per-label upsert path may call get_tag_id_by_name,
    # so the count is bounded by the number of labels, not labels x issues.
    assert get_tag_id_calls == len(labels)

    # Sanity: tags applied correctly.
    items = await adapter.find_items(ItemQuery())
    assert len(items) == 3
    by_number = {it.title: it for it in items}
    assert len(by_number["issue 1"].tag_ids) == 3
    assert len(by_number["issue 2"].tag_ids) == 2
    assert len(by_number["issue 3"].tag_ids) == 2
