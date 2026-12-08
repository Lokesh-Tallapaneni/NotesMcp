# ruff: noqa: F811
"""The Projects list row and the project page header name the same health (C-B5)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
HDR = {"X-Requested-With": "NotesMCP"}


def _both(seeded: Seeded, pid: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/projects")
        row = page.locator("tr", has=page.locator(f'a[href="/projects/{pid}"]'))
        expect(row).to_be_visible()
        out["list"] = row.locator("td").nth(1).inner_text().strip()
        page.goto(f"{seeded.base_url}/projects/{pid}")
        pill = page.locator("#title .pill")
        expect(pill).to_be_visible()
        out["page"] = pill.inner_text().strip()
        browser.close()
    return out


async def test_a_posted_health_reads_the_same_on_the_list_and_the_page(seeded: Seeded) -> None:
    svc = seeded.svc
    project = await svc.create_project("Health check")
    late = datetime.now(UTC) - timedelta(days=3)
    await svc.add_item(title="late", is_task=True, project_id=project.id, due_at=late)
    await svc.cache.add_project_update(
        str(project.id), author="me", body="Going well", health="at_risk"
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _both(seeded, str(project.id)))
    assert out == {"list": "At risk", "page": "At risk"}
