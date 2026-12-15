# ruff: noqa: F811
"""C9: Tasks groups by source, and a row's source tag opens the item in its own app."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from tests.e2e._tasks_menus import open_display  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e
ISSUE = "https://github.com/o/r/issues/1"


async def _github_task(seeded: Seeded) -> None:
    await seeded.svc.cache.upsert_project(id="gh-p", source="github", external_id="o/r", name="o/r")
    await seeded.svc.cache.upsert_item(
        id="gh-1",
        source="github",
        external_id="o/r#1",
        external_url=ISSUE,
        title="Fix the login bug",
        is_task=True,
        project_id="gh-p",
    )


def _with_github(route: Any) -> None:
    """Answer the navigation counts with GitHub connected beside local."""
    answer = route.fetch()
    body = answer.json()
    body["sources"] = [*body["sources"], {**body["sources"][0], "name": "github"}]
    route.fulfill(response=answer, body=json.dumps(body))


def _tasks(seeded: Seeded, two_sources: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.route("https://github.com/**", lambda route: route.fulfill(body="issue"))
        page = context.new_page()
        # Only local is configured: add GitHub in the answer the page learns its sources from.
        if two_sources:
            page.route("**/api/ui/nav/counts**", _with_github)
        page.goto(f"{seeded.base_url}/tasks")
        page.locator("#list .task").first.wait_for()
        panel = open_display(page)
        source = panel.locator('[data-g="source"]')
        out["offered"] = source.is_visible()
        if not two_sources:
            browser.close()
            return out
        source.click()
        expect(source).to_have_attribute("aria-pressed", "true")
        heads = page.locator("#list .group-head > span:first-child")
        expect(heads).to_have_count(2)
        out["heads"] = heads.all_inner_texts()
        page.keyboard.press("Escape")
        tag = page.locator('.task[data-id="gh-1"] a.src-tag')
        out["href"] = tag.get_attribute("href")
        out["target"] = tag.get_attribute("target")
        out["rel"] = tag.get_attribute("rel")
        out["label"] = tag.get_attribute("aria-label")
        with page.expect_popup() as popup:
            tag.click()
        out["opened"] = popup.value.url
        out["peeked"] = page.locator("#peek", has_text="Fix the login bug").count()
        out["saved"] = page.request.post(
            f"{seeded.base_url}/api/v1/saved-views",
            data={"scope": "tasks", "name": "By app", "state": {"group": "source"}},
            headers={"X-Requested-With": "NotesMCP"},
        ).status
        browser.close()
    return out


async def test_tasks_group_by_source_and_each_tag_opens_the_original(seeded: Seeded) -> None:
    await _github_task(seeded)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks(seeded, True))
    assert out["offered"] is True
    assert sorted(out["heads"]) == ["GitHub", "Local notes"], out
    assert (out["href"], out["target"]) == (ISSUE, "_blank")
    assert "noopener" in out["rel"] and "noreferrer" in out["rel"]
    assert out["label"] == "Open in GitHub"
    assert out["opened"] == ISSUE
    assert out["peeked"] == 0
    assert out["saved"] == 201


async def test_one_source_offers_no_source_grouping(seeded: Seeded) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _tasks(seeded, False))
    assert out["offered"] is False
