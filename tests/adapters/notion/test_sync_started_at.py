"""Regression: NotionAdapter.sync() must persist the pre-fetch timestamp.

If the persisted `last_sync_at` is taken AFTER the page loop completes,
edits made by other writers during the sync window are missed because
the next sync filters on the end-of-sync timestamp. Capture the timestamp
BEFORE fetching instead.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from notesmcp.adapters.notion import NotionAdapter
from notesmcp.adapters.notion import adapter as adapter_module

pytestmark = pytest.mark.asyncio


def _query_response(pages: list[dict]) -> httpx.Response:
    return httpx.Response(200, json={"results": pages, "has_more": False})


class _FakeClock:
    """Monotonically increasing fake clock; each call advances by 1 second."""

    def __init__(self, start: datetime) -> None:
        self._t = start

    def now(self, tz: object | None = None) -> datetime:
        current = self._t
        self._t = datetime.fromtimestamp(self._t.timestamp() + 1.0, tz=UTC)
        return current


async def test_sync_persists_pre_fetch_timestamp(
    adapter: NotionAdapter,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    start = datetime(2026, 5, 20, 12, 0, 0, tzinfo=UTC)
    clock = _FakeClock(start)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: object | None = None) -> datetime:  # type: ignore[override]
            return clock.now(tz)

    monkeypatch.setattr(adapter_module, "datetime", _FrozenDatetime)

    respx_mock.post("/v1/databases/db123/query").mock(return_value=_query_response([]))

    await adapter.sync()

    persisted = await adapter._cache.get_sync_state("last_sync_at")
    assert persisted is not None
    persisted_dt = datetime.fromisoformat(persisted)
    # Pre-fetch timestamp is the very first clock tick; loop completes strictly later.
    assert persisted_dt == start
    # Sanity: the clock has advanced beyond start, so a post-loop capture would differ.
    assert clock.now(UTC) > start


async def test_sync_persists_timestamp_before_page_application(
    adapter: NotionAdapter,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even when pages are applied (which themselves call datetime.now), the
    persisted sync timestamp is the one captured before fetching."""
    start = datetime(2026, 5, 20, 12, 0, 0, tzinfo=UTC)
    clock = _FakeClock(start)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: object | None = None) -> datetime:  # type: ignore[override]
            return clock.now(tz)

    monkeypatch.setattr(adapter_module, "datetime", _FrozenDatetime)

    page = {
        "id": "p1",
        "archived": False,
        "created_time": "2026-05-20T12:00:00.000Z",
        "last_edited_time": "2026-05-20T12:00:00.000Z",
        "properties": {
            "Name": {"title": [{"plain_text": "hi", "text": {"content": "hi"}}]},
            "Body": {"rich_text": [{"plain_text": "", "text": {"content": ""}}]},
            "Done": {"checkbox": False},
            "Project": {"select": {"name": "Work"}},
            "Tags": {"multi_select": []},
            "Due": {"date": None},
        },
    }
    respx_mock.post("/v1/databases/db123/query").mock(return_value=_query_response([page]))

    await adapter.sync()

    persisted = await adapter._cache.get_sync_state("last_sync_at")
    assert persisted is not None
    assert datetime.fromisoformat(persisted) == start
