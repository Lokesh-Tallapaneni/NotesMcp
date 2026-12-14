# ruff: noqa: E501, F811
"""D2 in a browser: runs are grouped, diffs read in plain words, Agents shows who is active (design D02)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

from notesmcp.security import api_keys as ak  # noqa: E402
from notesmcp.security.scope import Actor, acting_as  # noqa: E402
from tests.e2e.test_ui_smoke import Seeded, _in_browser_thread, _launch, seeded  # noqa: E402, F401

pytestmark = pytest.mark.e2e


def _review(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/review")
        head = page.locator(".group-head", has_text="claude-laptop")
        expect(head).to_be_visible()
        out["head"] = head.inner_text()
        out["rows"] = page.locator("#list .row").count()
        card = page.locator(".preview-card")
        out["card"] = card.inner_text()
        out["no_mono_box"] = page.locator("#list .mono").count() == 0
        out["move_line"] = page.locator(".diff-lines li", has_text="Moved").first.inner_text()
        # keep the whole run
        head.get_by_role("button", name="Keep 3").click()
        expect(page.locator(".toast.show", has_text="Kept 3 changes")).to_be_visible()
        expect(page.locator("#list .row", has_text="Summary of vendor call")).to_have_count(0)
        browser.close()
    return out


async def test_s01_a_run_is_grouped_with_a_preview_and_plain_diffs(seeded: Seeded) -> None:
    home = await seeded.svc.create_project("Home")
    other = await seeded.svc.add_item(title="paint the door", is_task=True)
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.add_item(
            title="Summary of vendor call",
            body="Agreed on the new price.",
            is_task=True,
            project_id=home.id,
            due_at=datetime.now(UTC) + timedelta(days=3),
        )
        await seeded.svc.set_project(other.id, home.id)
        await seeded.svc.update_item(other.id, title="paint the front door")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _review(seeded))
    assert "3 changes" in out["head"] and "claude-laptop" in out["head"] and out["rows"] == 3
    assert (
        "Summary of vendor call" in out["card"]
        and "in Home" in out["card"]
        and "Agreed on the new price." in out["card"]
    )
    assert out["no_mono_box"] is True and out["move_line"] == "Moved to Home"


def _agents(seeded: Seeded, busy_token: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.request.get(
            f"{seeded.base_url}/api/ui/nav/counts",
            headers={"Authorization": f"Bearer {busy_token}"},
        )
        page.goto(f"{seeded.base_url}/agents")
        expect(page.locator("#list table").first).to_be_visible()
        text = page.locator("#list").inner_text() + page.locator("#top").inner_text()
        out["active"] = "Active now" in text
        out["never"] = "Never used" in text
        out["no_register_jargon"] = "register_agent" not in text
        out["tile"] = page.locator("#top").inner_text()
        details = page.locator("details.coordination")
        out["collapsed"] = details.get_attribute("open") is None
        out["form_hidden"] = page.locator("#thread-text").is_hidden()
        details.locator("summary").click()
        out["form_visible"] = page.locator("#thread-text").is_visible()
        browser.close()
    return out


async def test_s02_agents_show_status_from_key_use_and_hide_coordination(seeded: Seeded) -> None:
    busy = await ak.mint(
        seeded.svc.cache, label="busy tool", scope="write", expires_at=None, kind="agent"
    )
    await ak.mint(
        seeded.svc.cache, label="quiet tool", scope="write", expires_at=None, kind="agent"
    )
    out = await asyncio.to_thread(_in_browser_thread, lambda: _agents(seeded, busy.token))
    assert out["active"] and out["never"] and out["no_register_jargon"]
    assert "Active now" in out["tile"]
    assert out["collapsed"] and out["form_hidden"] and out["form_visible"]


def _counts(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.goto(f"{seeded.base_url}/today")
        mark = page.locator("[data-unreviewed]")
        expect(mark).to_be_visible()
        out["today"] = mark.inner_text()
        page.goto(f"{seeded.base_url}/insights")
        expect(page.locator("#flow-note")).to_contain_text("by an agent, not yet reviewed")
        out["insights"] = page.locator("#flow-note").inner_text()
        page.goto(f"{seeded.base_url}/review")
        page.get_by_role("button", name="Keep 1 change").click()
        page.wait_for_timeout(600)
        page.goto(f"{seeded.base_url}/today")
        page.wait_for_selector("#capture-input")
        page.wait_for_timeout(500)
        out["mark_after_keep"] = page.locator("[data-unreviewed]").count()
        browser.close()
    return out


async def test_s03_counts_say_when_an_agent_did_some_of_the_work(seeded: Seeded) -> None:
    item = await seeded.svc.add_item(title="Agent finishes this", is_task=True)
    with acting_as(Actor(prefix="nmk_a", label="claude-laptop", scope="write")):
        await seeded.svc.mark_done(item.id)
    out = await asyncio.to_thread(_in_browser_thread, lambda: _counts(seeded))
    assert out["today"] == "1 by an agent, not yet reviewed"
    assert "1 of the done by an agent" in out["insights"]
    assert out["mark_after_keep"] == 0


def _broadcast_answers(seeded: Seeded) -> dict[str, Any]:
    out: dict[str, Any] = {}
    answers = [
        {"sent_to": [], "held": ["abc12345"], "skipped": {}},
        {"sent_to": ["abc12345"], "held": [], "skipped": {"def67890": "agent 'def67890' is gone"}},
    ]
    with sync_api.sync_playwright() as pw:
        browser = _launch(pw)
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.route(
            "**/api/v1/agents/broadcast",
            lambda route: route.fulfill(json=answers.pop(0), status=200),
        )
        page.goto(f"{seeded.base_url}/agents")
        page.locator("details.coordination summary").click()
        for n in (1, 2):
            page.locator("#thread-text").fill(f"hello {n}")
            # The send reloads the page's data; wait for it, so the next one is typed after.
            with page.expect_response(lambda r: "/api/v1/agents/list" in r.url):
                page.locator("#thread-form").evaluate("f => f.requestSubmit()")
            expect(page.locator("#thread-text")).to_have_value("")
            if n == 2:
                expect(page.locator("#thread-err")).not_to_have_text("")
            out[n] = page.locator("#thread-err").inner_text()
            out[f"open{n}"] = page.locator("details.coordination").get_attribute("open") is not None
        browser.close()
    return out


async def test_s04_a_broadcast_that_is_only_held_is_not_called_unreceived_and_misses_are_named(
    seeded: Seeded,
) -> None:
    # The coordination panel shows once a key exists.
    await ak.mint(seeded.svc.cache, label="a tool", scope="write", expires_at=None, kind="agent")
    out = await asyncio.to_thread(_in_browser_thread, lambda: _broadcast_answers(seeded))
    assert out[1] == ""
    assert out["open1"] and out["open2"]
    assert out[2] == "Not sent to def67890: agent 'def67890' is gone"
