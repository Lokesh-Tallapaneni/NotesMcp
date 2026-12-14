"""Connect splits the sources by role: services you sign in to, and files NotesMCP reads."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest

from tests.databases import make_cache

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.aggregator.build import build_sources  # noqa: E402
from notesmcp.aggregator.service import AggregatorService  # noqa: E402
from notesmcp.config import Settings  # noqa: E402
from notesmcp.credentials.store import CredentialStore  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_connect_wizard import PASSPHRASE, Server, _sign_in  # noqa: E402
from tests.e2e.test_settings_sources_fold import three_sources  # noqa: E402, F401
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402

pytestmark = pytest.mark.e2e


@pytest.fixture
async def services_and_a_file(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Server]:
    cache = make_cache(":memory:")
    await cache.open()
    await cache.migrate()
    settings = Settings()
    store = CredentialStore(cache=cache, master_key="test-master-key")
    sources = await build_sources(
        names=["local", "github", "notion", "dropbox"],
        cache=cache,
        settings=settings,
        credential_store=store,
    )
    svc = AggregatorService(cache=cache, sources=sources, settings=settings, credential_store=store)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", PASSPHRASE)
    async with LiveServer(create_app(service=svc)) as server:
        yield Server(base_url=f"http://{server.authority}", saved=[])


def _groups(server: Server) -> list[dict[str, Any]]:
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        _sign_in(page, server)
        page.locator("[data-pick]").first.wait_for(timeout=5000)
        groups = page.locator("[data-source-kind]").evaluate_all(
            """(els) => els.map((g) => ({
                kind: g.dataset.sourceKind,
                heading: g.querySelector('h2,h3').textContent.trim(),
                rows: [...g.querySelectorAll('.connect-row .title')].map((t) => t.textContent),
            }))"""
        )
        browser.close()
    return groups


async def test_connect_groups_services_apart_from_imported_files(
    services_and_a_file: Server,
) -> None:
    groups = await asyncio.to_thread(_in_browser_thread, lambda: _groups(services_and_a_file))
    assert groups == [
        {"kind": "service", "heading": "Connected services", "rows": ["GitHub", "Notion"]},
        {"kind": "file_feed", "heading": "Imported files", "rows": ["Dropbox"]},
    ]


async def test_a_group_with_nothing_in_it_is_not_drawn(three_sources: Server) -> None:  # noqa: F811
    groups = await asyncio.to_thread(_in_browser_thread, lambda: _groups(three_sources))
    assert [g["kind"] for g in groups] == ["service"]
