"""Kept comments in a browser: add, edit, delete with Undo, on a local item and a record."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from veloce import LiveServer  # noqa: E402

from notesmcp.services import record_types, records  # noqa: E402
from notesmcp.web.app import create_app  # noqa: E402
from tests.e2e.test_ui_smoke import _in_browser_thread, _launch  # noqa: E402
from tests.records_shapes import job_types  # noqa: E402
from tests.web.conftest import _build_aggregator  # noqa: E402

pytestmark = pytest.mark.e2e
H = {"X-Requested-With": "NotesMCP"}


@dataclass(frozen=True)
class World:
    base: str
    item: str
    record: str


@pytest.fixture
async def world() -> AsyncIterator[World]:
    svc = await _build_aggregator()
    project = str((await svc.create_project("Jobs")).id)
    await record_types.define_type(svc, project, job_types("enforce")["Company"], author="seed")
    made = await records.write_record(
        svc, project, "Company", {"name": "Google"}, upsert=False, author="seed"
    )
    item = await svc.add_item(title="Pay rent", is_task=True)
    async with LiveServer(create_app(service=svc)) as live:
        yield World(f"http://{live.authority}", str(item.id), str(made.record["id"]))


def _thread(page: Any, text: str) -> None:
    page.locator("#cm-text").fill(text)
    page.get_by_role("button", name="Comment", exact=True).click()


def _item_flow(w: World) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{w.base}/item/{w.item}")
        expect(page.locator('#cm-list[aria-busy="false"]')).to_be_attached()
        expect(page.locator("#cm-list [data-cm]")).to_have_count(0)
        out["note"] = page.locator("#cm-note").inner_text()
        _thread(page, "Paid half")
        expect(page.locator(".toast").last).to_contain_text("Comment added to: Pay rent")
        expect(page.locator("#cm-list")).to_contain_text("Paid half")
        out["author"] = page.locator("#cm-list [data-cm] b").first.inner_text()
        page.get_by_role("button", name="Edit", exact=True).last.click()
        page.locator("#cm-edit-text").fill("Paid all")
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.locator("#cm-list")).to_contain_text("Paid all")
        out["edited"] = page.locator("#cm-list .meta").first.inner_text()
        page.get_by_role("button", name="Delete comment").click()
        expect(page.locator(".toast").last).to_contain_text("Comment deleted from: Pay rent")
        expect(page.locator("#cm-list [data-cm]")).to_have_count(0)
        page.locator(".toast").last.get_by_role("button", name="Undo").click()
        expect(page.locator("#cm-list")).to_contain_text("Paid all")
        page.reload()
        expect(page.locator("#cm-list")).to_contain_text("Paid all")
        browser.close()
    return out


def _record_flow(w: World) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 390, "height": 844}).new_page()
        page.goto(f"{w.base}/record/{w.record}")
        expect(page.locator('#cm-list[aria-busy="false"]')).to_be_attached()
        expect(page.locator("#cm-list [data-cm]")).to_have_count(0)
        page.locator("#cm-send").click()
        out["empty"] = page.locator("#cm-err").inner_text()
        _thread(page, "Called the recruiter")
        expect(page.locator(".toast").last).to_contain_text("Comment added to: Google")
        expect(page.locator("#cm-list")).to_contain_text("Called the recruiter")
        out["wide"] = page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()
    return out


async def test_a_local_item_comment_is_added_edited_deleted_and_undone(world: World) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _item_flow(world))
    assert out["note"] == "" and out["author"] == "You"
    assert "edited" in out["edited"]


async def test_a_record_takes_comments_on_a_phone(world: World) -> None:
    out = await asyncio.to_thread(_in_browser_thread, lambda: _record_flow(world))
    assert out["empty"] == "Write a comment first."
    assert out["wide"] is True
