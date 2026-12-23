"""The export reads every section at one point in time."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from notesmcp.aggregator.build import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.clock import LocalDay
from notesmcp.credentials.store import CredentialStore
from notesmcp.services import export as export_service
from tests.databases import make_cache
from tests.services._export import exported


async def _aggregator(tmp_path: Path) -> AggregatorService:
    cache = make_cache(str(tmp_path / "export.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key=None)
    sources = await build_sources(
        names=["local"], cache=cache, settings=settings, credential_store=store
    )
    return AggregatorService(
        cache=cache, sources=sources, settings=settings, credential_store=store
    )


async def test_a_write_between_two_sections_is_not_in_the_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agg = await _aggregator(tmp_path)
    await agg.cache.upsert_item(id="early", source="local", external_id=None, title="Early")
    read_small_sections = export_service._small_sections

    async def then_write(cache: UnifiedCache) -> dict[str, Any]:
        sections = await read_small_sections(cache)
        await agg.cache.upsert_item(id="late", source="local", external_id=None, title="Late")
        return sections

    monkeypatch.setattr(export_service, "_small_sections", then_write)
    body = await exported(agg)
    assert [i["title"] for i in body["items"]] == ["Early"]
    assert await agg.cache.get_item_row("late") is not None
    await agg.cache.close()


async def test_an_abandoned_export_releases_its_snapshot(tmp_path: Path) -> None:
    agg = await _aggregator(tmp_path)
    chunks = export_service.export_chunks(agg)
    await anext(chunks)
    await chunks.aclose()
    async with agg.cache.transaction():
        await agg.cache.upsert_item(id="w", source="local", external_id=None, title="w")
    body = await exported(agg)
    assert [i["id"] for i in body["items"]] == ["w"]
    await agg.cache.close()


def test_the_export_file_is_named_by_the_local_day_and_time() -> None:
    evening_in_utc = LocalDay(
        zone=ZoneInfo("Asia/Kolkata"), clock=lambda: datetime(2026, 12, 7, 20, 13, 2, tzinfo=UTC)
    )
    assert export_service.export_filename(evening_in_utc) == "notesmcp-export-20261208-014302.json"
