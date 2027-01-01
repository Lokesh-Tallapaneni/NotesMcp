# ruff: noqa: F401, F811
"""An agent's answer shown live while its turn runs, in a browser with a fake runtime."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

import pytest

from notesmcp.agent_sessions.runtime import Progress
from tests.agent_sessions.fake_runtime import Script
from tests.e2e.test_agent_chats import (
    PHONE,
    WIDE,
    H,
    Live,
    _agent,
    _back_to_cards,
    _browse,
    _card,
    _open_chat,
    _say,
    live,
)

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.e2e


def _streaming(live: Live, progress: list[Progress], hold_turn: int = 1) -> threading.Event:
    """Planner reports ``progress``, then waits in turn ``hold_turn`` until the gate opens."""
    gate = threading.Event()

    def behaviour(text: str, n: int) -> str:
        if n == hold_turn:
            gate.wait(20)
        return f"done:{n}"

    live.scripts["planner"] = Script(behaviour=behaviour, progress=progress)
    return gate


def _rows(locator: Any) -> list[str]:
    # Just unfolded rows are not laid out yet, and read without the spaces between their parts.
    expect(locator.first).to_be_visible()
    return [" ".join(t.split()) for t in locator.all_inner_texts()]


def _start(page: Any, live: Live, text: str = "go") -> Any:
    _agent(page, live, "Planner")
    page.goto(f"{live.base_url}/agents")
    chat = _open_chat(page, "Planner")
    _say(chat, text)
    return chat


async def test_answer_grows_before_the_turn_ends(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "Hello "), Progress("text", "world")])

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        bubble = chat.locator("[data-progress]")
        expect(bubble.locator(".ac-body")).to_have_text("Hello world")
        running = bubble.locator(".ac-meta").inner_text()
        caret = bubble.locator(".ac-caret").count()
        gate.set()
        expect(chat.locator(".ac-agent", has_text="done:1")).to_be_visible()
        expect(bubble).to_have_count(0)
        return {"running": running, "caret": caret}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["running"].startswith("Planner is answering… 0:0")
    assert out["caret"] == 1


@pytest.mark.parametrize("viewport", [WIDE, PHONE], ids=["wide", "phone"])
async def test_stop_this_answer_stays_in_view_while_a_long_answer_grows(
    live: Live, viewport: dict[str, int]
) -> None:
    long = "\n".join(f"Line {i} of a long answer." for i in range(200))
    gate = _streaming(live, [Progress("text", long)])

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        bubble = chat.locator("[data-progress]")
        expect(bubble.locator(".ac-body")).to_contain_text("Line 199")
        log = chat.locator(".ac-log")
        log.evaluate("el => { el.scrollTop = el.scrollHeight; }")
        stop, frame = bubble.locator(".ac-stop").bounding_box(), log.bounding_box()
        gate.set()
        return {"stop": stop["y"], "top": frame["y"], "bottom": frame["y"] + frame["height"]}

    out = await _browse(live, viewport, run)
    assert out["errors"] == []
    assert out["top"] <= out["stop"] < out["bottom"]


async def test_the_header_time_counts_while_the_agent_answers(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "Working on it")])

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        expect(chat.locator("[data-progress] .ac-body")).to_have_text("Working on it")
        head = chat.locator("[data-ac-state]")
        expect(head).to_contain_text("Answering a message 0:02", timeout=5000)
        # The agent's card beside the chat says it works, with a pulsing dot.
        _back_to_cards(page)
        dot = _card(page, "agent", "Planner").locator(".as-working")
        pulse = dot.evaluate("el => getComputedStyle(el, '::before').animationName")
        gate.set()
        return {"pulse": pulse}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["pulse"] == "busy-pulse"


async def test_steps_show_while_running_and_collapse_after(live: Live) -> None:
    gate = _streaming(
        live,
        [
            Progress("step", step_id="s1", label="Read the notes", outcome="done"),
            Progress("step", step_id="s2", label="Search items", outcome="running"),
        ],
    )

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        steps = chat.locator("[data-progress] .ac-steps")
        expect(steps.locator(".ac-step")).to_have_count(2)
        live_rows = _rows(steps.locator(".ac-step"))
        live_open = steps.evaluate("d => d.open")
        gate.set()
        answer = chat.locator(".ac-agent", has_text="done:1")
        folded = answer.locator("details.ac-steps")
        expect(folded.locator("summary")).to_have_text(re.compile(r"^Took \d+:\d\d · 2 steps$"))
        closed = not folded.evaluate("d => d.open")
        folded.locator("summary").click()
        expect(folded.locator(".ac-step")).to_have_count(2)
        return {
            "live_rows": live_rows,
            "live_open": live_open,
            "closed": closed,
            "stored": _rows(folded.locator(".ac-step")),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["live_rows"] == ["✓ Read the notes (done)", "⟳ Search items (running)"]
    assert out["live_open"] is True
    assert out["closed"] is True
    # A step still running when the answer ended is kept as stopped, not left spinning.
    assert out["stored"] == ["✓ Read the notes (done)", "■ Search items (stopped)"]


async def test_a_helper_shows_what_it_is_doing_and_its_own_steps_fold_under_it(
    live: Live,
) -> None:
    gate = _streaming(
        live,
        [
            Progress("step", step_id="s1", label="Read the notes", outcome="done"),
            Progress("step", step_id="h1", label="Helper: Check the app", helper=True),
            Progress("step", step_id="c1", label="Read app.kt", outcome="done", parent="h1"),
            Progress("step", step_id="c2", label="Ran gradle test", parent="h1"),
        ],
    )

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        steps = chat.locator("[data-progress] .ac-steps")
        expect(steps.locator("summary").first).to_have_text("4 steps, 1 helper working")
        helper = steps.locator(".ac-helper")
        helper_line = " ".join(helper.inner_text().split())
        folded = helper.locator("details.ac-helper-steps")
        was_open = folded.evaluate("d => d.open")
        folded.locator("summary").click()
        own = _rows(folded.locator(".ac-step"))
        gate.set()
        answer = chat.locator(".ac-agent", has_text="done:1")
        stored = answer.locator("details.ac-steps")
        stored.locator("summary").click()
        expect(stored.locator(".ac-helper")).to_have_count(1)
        return {
            "helper_line": helper_line,
            "was_open": was_open,
            "own": own,
            "stored_helper": " ".join(stored.locator(".ac-helper").inner_text().split()),
        }

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["helper_line"].startswith("⟳ Helper: Check the app (running) · Ran gradle test")
    assert out["was_open"] is False
    assert out["own"] == ["✓ Read app.kt (done)", "⟳ Ran gradle test (running)"]
    # It never reported an end, so once the answer is in it reads stopped, not running forever.
    assert out["stored_helper"].startswith("■ Helper: Check the app (stopped)")


async def test_thinking_is_folded(live: Live) -> None:
    gate = _streaming(live, [Progress("thinking", "weighing two plans"), Progress("text", "So")])

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        thinking = chat.locator("[data-progress] details.ac-thinking")
        expect(thinking.locator("summary")).to_have_text("Thinking (as shared by the agent)")
        folded = not thinking.evaluate("d => d.open")
        hidden = chat.get_by_text("weighing two plans").is_hidden()
        thinking.locator("summary").click()
        expect(chat.get_by_text("weighing two plans")).to_be_visible()
        gate.set()
        return {"folded": folded, "hidden": hidden}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out == {"folded": True, "hidden": True, "errors": []}


async def test_reload_mid_turn_shows_progress_so_far(live: Live) -> None:
    gate = _streaming(
        live,
        [
            Progress("text", "Half an answer"),
            Progress("step", step_id="s1", label="Read the notes", outcome="done"),
        ],
    )

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        expect(chat.locator("[data-progress] .ac-body")).to_have_text("Half an answer")
        page.reload()
        bubble = page.locator(".ac-chat [data-progress]")
        expect(bubble.locator(".ac-body")).to_have_text("Half an answer")
        steps = _rows(bubble.locator(".ac-step"))
        gate.set()
        expect(page.locator(".ac-chat .ac-agent", has_text="done:1")).to_be_visible()
        return {"steps": steps}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["steps"] == ["✓ Read the notes (done)"]


async def test_streaming_while_scrolled_up_does_not_move_the_page(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "streamed " * 40)], hold_turn=4)

    def behaviour(text: str, n: int) -> str:
        # Three tall answers fill the chat; the fourth streams while you read the top.
        if n == 4:
            gate.wait(20)
            return "done:4"
        return "line\n" * 30 + f"done:{n}"

    live.scripts["planner"].behaviour = behaviour

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        for n, word in enumerate(("one", "two", "three"), start=1):
            _say(chat, word)
            expect(chat.locator(".ac-agent", has_text=f"done:{n}")).to_be_visible()
        log = chat.locator(".ac-log")
        log.evaluate("el => { el.scrollTop = 0; }")
        page.wait_for_timeout(200)
        sent = page.request.post(
            f"{live.base_url}/api/v1/agent-chats/{'direct:' + agent['key_prefix']}/posts",
            data={"body": "four"},
            headers=H,
        )
        assert sent.status == 201, sent.text()
        expect(chat.locator("[data-progress] .ac-body")).to_contain_text("streamed")
        top = log.evaluate("el => el.scrollTop")
        window_y = page.evaluate("window.scrollY")
        gate.set()
        return {"top": top, "window_y": window_y}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["top"] == 0
    assert out["window_y"] == 0


async def test_reduced_motion_has_no_caret_animation(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "Hello")])

    def run(page: Any) -> dict[str, Any]:
        page.emulate_media(reduced_motion="reduce")
        chat = _start(page, live)
        caret = chat.locator("[data-progress] .ac-caret")
        expect(caret).to_have_count(1)
        # The progress line is redrawn as text streams in, so the style is awaited, not read once.
        expect(caret).to_have_css("animation-name", "none")
        page.emulate_media(reduced_motion="no-preference")
        expect(caret).to_have_css("animation-name", "ac-caret")
        gate.set()
        return {}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []


def _hear(page: Any, message: str) -> None:
    """Deliver ``message`` the way another tab relays what the live stream said."""
    page.evaluate("m => new BroadcastChannel('nm-live').postMessage(m)", message)


async def test_an_event_heard_twice_is_shown_once(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "Half an answer")])

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "go")
        body = chat.locator("[data-progress] .ac-body")
        expect(body).to_have_text("Half an answer")
        chat_id = "direct:" + agent["key_prefix"]
        view = page.request.get(f"{live.base_url}/api/ui/agent-chats/{chat_id}/view", headers=H)
        p = view.json()["progress"][0]
        event = {
            "type": "agent_progress", "agent": p["agent_id"], "turn": p["turn_id"],
            "chat": chat_id, "text": "Half an answer", "thinking": "", "steps": [],
            "more_steps": 0, "part": p["part"], "done": False,
        }  # fmt: skip
        _hear(page, "live|agent_progress|" + json.dumps(event))
        # A later event after a gap is not appended; the chat is read again instead.
        gap = {**event, "part": p["part"] + 5, "text": "X"}
        _hear(page, "live|agent_progress|" + json.dumps(gap))
        page.wait_for_timeout(600)
        shown = body.inner_text()
        gate.set()
        return {"shown": shown, "part": p["part"]}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["part"] >= 1
    assert out["shown"] == "Half an answer"


async def test_an_answer_whose_end_was_missed_goes_after_a_resync(live: Live) -> None:
    gate = _streaming(live, [Progress("text", "Hello")])
    gate.set()

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "go")
        expect(chat.locator(".ac-agent", has_text="done:1")).to_be_visible()
        stale = {
            "type": "agent_progress", "agent": agent["id"], "turn": "turn-unheard-end",
            "chat": "direct:" + agent["key_prefix"], "text": "still going?", "thinking": "",
            "steps": [], "more_steps": 0, "part": 1, "done": False,
        }  # fmt: skip
        _hear(page, "live|agent_progress|" + json.dumps(stale))
        bubble = chat.locator("[data-progress]")
        expect(bubble).to_have_count(1)
        _hear(page, "item_changed|" + json.dumps({"op": "resync", "count": 70, "seq": 99}))
        expect(bubble).to_have_count(0)
        return {}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []


async def test_finished_blocks_show_as_markdown_while_the_answer_streams(live: Live) -> None:
    gate = _streaming(
        live,
        [
            Progress("text", "## Plan\n\n| Step | Who |\n|---|---|\n| Read | Planner |\n\n"),
            Progress("text", "```py\nprint(1)\n```\n\nNow writing **the res"),
        ],
    )

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live)
        body = chat.locator("[data-progress] .ac-body")
        expect(body.locator("table")).to_be_visible()
        expect(body.locator(".ac-tail")).to_have_text("Now writing **the res")
        live_shape = {
            "heading": body.locator("h3").inner_text(),
            "cells": _rows(body.locator("td")),
            "copy": body.locator(".md-copy").count(),
            "caret_in_tail": body.locator(".ac-tail .ac-caret").count(),
        }
        page.reload()
        again = page.locator(".ac-chat [data-progress] .ac-body")
        expect(again.locator("table")).to_be_visible()
        expect(again.locator(".ac-tail")).to_have_text("Now writing **the res")
        gate.set()
        expect(page.locator(".ac-chat .ac-agent", has_text="done:1")).to_be_visible()
        return live_shape

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["heading"] == "Plan"
    assert out["cells"] == ["Read", "Planner"]
    assert out["copy"] == 1
    assert out["caret_in_tail"] == 1


@pytest.mark.parametrize("viewport", [WIDE, PHONE], ids=["wide", "phone"])
async def test_stop_and_send_now_answers_the_queued_message_next(
    live: Live, viewport: dict[str, int]
) -> None:
    gate = _streaming(live, [Progress("text", "Writing the report")])

    def run(page: Any) -> dict[str, Any]:
        chat = _start(page, live, "write the report")
        expect(chat.locator("[data-progress] .ac-body")).to_have_text("Writing the report")
        _say(chat, "no, the summary")
        now = chat.locator(".ac-queued [data-ac-send-now]")
        expect(now).to_have_text("Stop and send now")
        now.click()
        toasts = page.locator(".toast-stack")
        expect(toasts).to_contain_text("Stopped and sent now: no, the summary")
        expect(chat.locator(".ac-agent", has_text="done:2")).to_be_visible()
        expect(chat.locator(".ac-queued")).to_be_hidden()
        first = chat.locator(".ac-mine", has_text="write the report").locator(".ac-status")
        status = " ".join(first.inner_text().split())
        gate.set()
        return {"status": status}

    out = await _browse(live, viewport, run)
    assert out["errors"] == []
    assert out["status"].startswith("■ Stopped by you")


async def test_stop_all_shows_while_two_agents_answer_and_stops_both(live: Live) -> None:
    gate = threading.Event()

    def held(text: str, n: int) -> str:
        if n == 1:
            gate.wait(20)
        return f"done:{n}"

    live.scripts["planner"] = Script(behaviour=held, progress=[Progress("text", "Planning")])
    live.scripts["builder"] = Script(behaviour=held, progress=[Progress("text", "Building")])

    def run(page: Any) -> dict[str, Any]:
        planner, builder = _agent(page, live, "Planner"), _agent(page, live, "Builder")
        made = page.request.post(
            f"{live.base_url}/api/v1/agent-groups",
            data={
                "name": "Launch",
                "members": [planner["key_prefix"], builder["key_prefix"]],
                "mode": "auto",
            },
            headers=H,
        )
        assert made.status == 201, made.text()
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Launch")
        _say(chat, "go, both of you")
        row = chat.locator(".ac-answering")
        expect(row).to_contain_text("are answering")
        words = " ".join(row.inner_text().split())
        row.get_by_role("button", name="Stop all").click()
        expect(page.locator(".toast-stack")).to_contain_text("Stopped all answers in Launch")
        expect(chat.locator("[data-progress]")).to_have_count(0)
        expect(row).to_be_hidden()
        gate.set()
        return {"words": words}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["words"] in (
        "Builder and Planner are answering Stop all",
        "Planner and Builder are answering Stop all",
    )


async def test_each_helper_keeps_its_own_fold_while_the_answer_grows(live: Live) -> None:
    gate = _streaming(
        live,
        [
            Progress("step", step_id="h1", label="Helper: Check the app", helper=True),
            Progress("step", step_id="c1", label="Read app.kt", outcome="done", parent="h1"),
            Progress("step", step_id="h2", label="Helper: Check the docs", helper=True),
            Progress("step", step_id="c2", label="Read README", outcome="done", parent="h2"),
        ],
    )

    def run(page: Any) -> dict[str, Any]:
        agent = _agent(page, live, "Planner")
        page.goto(f"{live.base_url}/agents")
        chat = _open_chat(page, "Planner")
        _say(chat, "go")
        folds = chat.locator("[data-progress] details.ac-helper-steps")
        expect(folds).to_have_count(2)
        folds.nth(0).locator("summary").click()
        expect(folds.nth(0)).to_have_attribute("open", "")
        chat_id = "direct:" + agent["key_prefix"]
        view = page.request.get(f"{live.base_url}/api/ui/agent-chats/{chat_id}/view", headers=H)
        p = view.json()["progress"][0]
        event = {
            "type": "agent_progress", "agent": p["agent_id"], "turn": p["turn_id"],
            "chat": chat_id, "text": "More to say", "thinking": "", "steps": [],
            "more_steps": 0, "part": p["part"] + 1, "done": False,
        }  # fmt: skip
        _hear(page, "live|agent_progress|" + json.dumps(event))
        expect(chat.locator("[data-progress] .ac-body")).to_contain_text("More to say")
        page.wait_for_timeout(200)
        opened = [fold.evaluate("d => d.open") for fold in folds.all()]
        gate.set()
        return {"opened": opened}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["opened"] == [True, False]
