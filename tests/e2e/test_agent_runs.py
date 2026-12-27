# ruff: noqa: F401, F811
"""An automation that asks an agent, from its form to the run's answer, in a browser."""

from __future__ import annotations

import re
from typing import Any

import pytest

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agent_sessions.runtime import TurnError
from notesmcp.services import automation_agent_runs as runs
from notesmcp.services import automation_delivery as delivery
from tests.agent_sessions.fake_runtime import Script
from tests.e2e.test_agent_chats import PHONE, WIDE, H, Live, _agent, _browse, live

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def _automation(page: Any, live: Live, agent_id: str, **agent: str) -> str:
    """An automation that is on and asks ``agent_id`` about each new item."""
    url = f"{live.base_url}/api/v1/automations"
    body = {"name": "Triage", "events": ["item.created"], "message": "Look at {{ item.title }}",
            "agent": {"agent_id": agent_id, **agent}}  # fmt: skip
    made = page.request.post(url, data=body, headers=H)
    assert made.status == 201, made.text()
    draft = made.json()
    on = page.request.patch(
        f"{url}/{draft['id']}",
        data={"enabled": True, "updated_at": draft["updated_at"]},
        headers=H,
    )
    assert on.ok, on.text()
    return str(draft["id"])


def _happen(live: Live, *titles: str) -> None:
    for title in titles:
        live.call(live.svc.add_item(title=title, body="It broke."))
    live.call(delivery.deliver_due(live.svc, live.svc.clock()))


def _advance(live: Live) -> None:
    live.call(runs.advance(live.svc, live.wake, live.sup))


def _until_done(page: Any, live: Live) -> None:
    done = page.locator(".ac-list .as-ok")
    for _ in range(50):
        _advance(live)
        if done.count():
            return
        page.wait_for_timeout(100)
    raise AssertionError("the run did not end: " + page.locator(".ac-list").inner_text())


async def test_the_form_saves_an_automation_that_asks_an_agent(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.request.patch(
            f"{live.base_url}/api/v1/agents/{agent['id']}",
            data={"permission_mode": "full"},
            headers=H,
        )
        _happen(live, "Bug")
        page.goto(f"{live.base_url}/settings?tab=automations")
        page.get_by_role("button", name="New automation").click()
        form = page.locator("#automation-form")
        form.locator("[name=name]").fill("Triage")
        form.get_by_label("Task completed").uncheck()
        form.get_by_label("Item created").check()
        expect(form.locator("#look-back")).to_contain_text("1 run in the last 7 days")
        # Each kind keeps what was typed while you look at the other.
        form.locator("[name=message]").fill("Look at {{ item.title }}")
        form.get_by_role("button", name="Send a message").click()
        expect(form.locator("#then-fields")).to_contain_text("There is no channel")
        form.get_by_role("button", name="Ask an agent").click()
        expect(form.locator("[name=message]")).to_have_value("Look at {{ item.title }}")
        note = form.locator("#then-note")
        expect(note).to_contain_text("until you press Run or Skip")
        height = note.bounding_box()["height"]
        form.get_by_role("button", name="Automatic").click()
        expect(note).to_contain_text("Planner can change anything on this computer")
        moved = note.bounding_box()["height"] - height
        form.get_by_role("button", name="Ask me first").click()
        form.get_by_role("button", name="Preview").click()
        expect(form.locator("#auto-try")).to_contain_text("With this item, as information only")
        form.get_by_role("button", name="Save, off").click()
        card = page.locator("[data-auto]")
        expect(card).to_contain_text("Item created → ask Planner, you approve each run")
        saved = page.request.get(f"{live.base_url}/api/v1/automations", headers=H).json()
        return {"moved": moved, "agent": saved["items"][0]["agent"], "on": saved["items"][0]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["moved"] == 0, "the note keeps its place whatever it says"
    assert (out["agent"]["start"], out["agent"]["chat"]) == ("ask", "new")
    assert out["on"]["enabled"] is False


async def test_a_run_waits_starts_and_answers_as_a_conversation(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _automation(page, live, _agent(page, live, "Planner")["id"])
        page.goto(f"{live.base_url}/agents")
        _happen(live, "Login times out")
        expect(page.locator("[data-dir-tab=runs] .ac-badge")).to_contain_text("1")
        page.locator("[data-dir-tab=runs]").click()
        page.locator("[data-run]").click()
        pane = page.locator(".ac-chat")
        expect(pane).to_contain_text("Planner will be told:")
        expect(pane.locator(".run-prompt")).to_have_text("Look at Login times out")
        expect(pane).to_contain_text("With this item, as information only")
        pane.get_by_role("button", name="Run", exact=True).click()
        _until_done(page, live)
        expect(pane).to_contain_text("Planner was told")
        expect(pane.locator(".ac-agent")).to_be_visible()
        # The answer does not quote the prompt as if you had typed it.
        quotes = pane.locator(".ac-agent .ac-quote").count()
        url = page.url
        page.locator(".run-group").click()
        expect(pane.locator(".run-figures")).to_contain_text("Runs")
        page.go_back()
        expect(pane.locator(".ac-agent")).to_be_visible()
        return {"quotes": quotes, "url": url, "back": page.url}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["quotes"] == 0
    assert "?chat=" in out["url"] and out["back"] == out["url"]


async def test_skipping_on_a_phone_records_it_and_goes_back_to_the_list(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _automation(page, live, _agent(page, live, "Planner")["id"])
        _happen(live, "Login times out")
        page.goto(f"{live.base_url}/agents?tab=runs")
        page.locator("[data-run]").click()
        pane = page.locator(".ac-chat")
        pane.get_by_role("button", name="Skip").click()
        expect(pane).to_contain_text("Skipped by you")
        expect(pane.locator("[data-run-start]")).to_have_count(0)
        pane.get_by_role("button", name="Back to runs").click()
        expect(page.locator(".ac-list [data-run]")).to_contain_text("Skipped by you")
        wide = page.evaluate(
            "document.documentElement.scrollWidth > document.documentElement.clientWidth"
        )
        return {"wide": wide}

    out = await _browse(live, PHONE, run)
    assert out["errors"] == [] and out["wide"] is False


async def test_a_waiting_link_opens_the_run_and_an_edit_link_its_form(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        _automation(page, live, _agent(page, live, "Planner")["id"])
        _happen(live, "Login times out")
        page.goto(f"{live.base_url}/settings?tab=automations")
        page.get_by_role("link", name="1 waits for you").click()
        pane = page.locator(".ac-chat")
        expect(pane.get_by_role("button", name="Run", exact=True)).to_be_visible()
        pane.locator("[data-run-over]").click()
        pane.get_by_role("link", name="Edit").click()
        expect(page.locator("#automation-form [name=name]")).to_have_value("Triage")
        return {"url": page.url}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert "edit=" not in out["url"], "a reload does not open the form again"


async def test_a_failed_run_runs_again_as_a_run(live: Live) -> None:
    def behave(text: str, n: int) -> str:
        if n < 3:  # one try and its retry
            raise TurnError("failed", "the model refused")
        return "ok"

    live.scripts["planner"] = Script(behaviour=behave)

    def run(page: Any) -> dict[str, Any]:
        _automation(page, live, _agent(page, live, "Planner")["id"], start="auto")
        page.goto(f"{live.base_url}/agents?tab=runs")
        _happen(live, "Login times out")
        failed = page.locator(".ac-list .as-failed")
        for _ in range(100):
            _advance(live)
            if failed.count():
                break
            page.wait_for_timeout(100)
        page.locator(".ac-list [data-chat]").click()
        pane = page.locator(".ac-chat")
        expect(pane.get_by_role("button", name="Send again")).to_have_count(0)
        live.scripts["planner"].behaviour = lambda text, n: "ok"
        pane.get_by_role("button", name="Run again").click()
        _until_done(page, live)
        expect(pane.locator(".ac-agent")).to_be_visible()
        return {"runs": page.locator(".ac-list [data-chat]").count()}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == [] and out["runs"] == 2
    assert "It broke." in live.scripts["planner"].texts[-1], "it lost what it is about"


async def test_a_page_that_fails_to_load_offers_another_try_and_a_refresh_keeps_it(
    live: Live,
) -> None:
    def run(page: Any) -> dict[str, Any]:
        _automation(page, live, _agent(page, live, "Planner")["id"])
        _happen(live, "Login times out")
        page.goto(f"{live.base_url}/agents?tab=runs")
        view = re.compile(r"/api/ui/agent-runs/[^/]+/view")
        page.route(view, lambda route: route.fulfill(status=503, json={"error": "busy"}))
        page.locator("[data-run]").click()
        pane = page.locator(".ac-chat")
        expect(pane).to_contain_text("This did not load")
        expect(pane.get_by_role("button", name="Back to runs")).to_have_count(1)
        page.unroute(view)
        pane.get_by_role("button", name="Try again").click()
        expect(pane.locator(".run-prompt")).to_be_visible()
        page.route(view, lambda route: route.fulfill(status=503, json={"error": "busy"}))
        with page.expect_response(view):
            _happen(live, "Another")
        page.wait_for_timeout(300)
        return {"kept": pane.locator(".run-prompt").count()}

    out = await _browse(live, PHONE, run)
    assert out["kept"] == 1


async def test_a_run_stopped_part_way_or_never_started_runs_again(live: Live) -> None:
    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        _automation(page, live, agent["id"])
        page.goto(f"{live.base_url}/agents?tab=runs")
        _happen(live, "Login times out")
        store = live.svc.cache.automation_agents
        (waiting,) = live.call(store.list_open_agent_runs("waiting", limit=5))
        live.call(
            store.end_agent_run(
                waiting.id, "failed", was=("waiting",), reason="no room", at=live.svc.clock()
            )
        )
        page.goto(f"{live.base_url}/agents?run={waiting.id}")
        pane = page.locator(".ac-chat")
        expect(pane.locator(".run-foot")).to_contain_text("no room")
        pane.get_by_role("button", name="Run again").click()
        expect(pane.locator(".ac-agent")).to_be_visible()
        # What a stop leaves when part of the answer was written: a turn that is done, by you.
        agents = live.svc.cache.agents
        for _ in range(50):
            (turn,) = live.call(agents.list_agent_turns(agent["id"], after=None, limit=1))
            if turn.outcome == "done":
                break
            page.wait_for_timeout(100)
        live.call(agents.update_agent_turn(turn.id, outcome="done", error=STOPPED_BY_YOU))
        _advance(live)
        page.reload()
        expect(pane.locator(".ac-run")).to_contain_text("Stopped by you")
        expect(pane.get_by_role("button", name="Run again")).to_be_visible()
        return {}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
