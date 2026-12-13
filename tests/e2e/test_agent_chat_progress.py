# ruff: noqa: F401, F811
"""An agent's answer shown live while its turn runs, in a browser with a fake runtime."""

from __future__ import annotations

import threading
from typing import Any

import pytest

from notesmcp.agent_sessions.runtime import Progress
from tests.agent_sessions.fake_runtime import Script
from tests.e2e.test_agent_chats import (
    WIDE,
    H,
    Live,
    _agent,
    _browse,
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
        expect(folded.locator("summary")).to_have_text("2 steps")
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
    assert out["stored"] == out["live_rows"]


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
        name = caret.evaluate("el => getComputedStyle(el).animationName")
        page.emulate_media(reduced_motion="no-preference")
        blinking = caret.evaluate("el => getComputedStyle(el).animationName")
        gate.set()
        return {"reduced": name, "normal": blinking}

    out = await _browse(live, WIDE, run)
    assert out["errors"] == []
    assert out["reduced"] == "none"
    assert out["normal"] == "ac-caret"
