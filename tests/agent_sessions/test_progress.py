"""A running turn's live progress: bounded in memory, published at most every 200 ms."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from notesmcp.agent_sessions.progress import (
    MAX_STEPS,
    MAX_TEXT_BYTES,
    MAX_THINKING_BYTES,
    ProgressPump,
    TurnProgress,
)
from notesmcp.agent_sessions.runtime import Progress


def _turn() -> TurnProgress:
    return TurnProgress(agent_id="a1", turn_id="t1", chat_id="direct:nmcp_a")


async def test_progress_events_are_coalesced_to_200ms() -> None:
    progress = _turn()
    seen: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        seen.append(event)

    pump = ProgressPump(progress, publish, interval_s=0.2)
    loop = asyncio.get_running_loop()
    started = loop.time()
    task = asyncio.create_task(pump.run())
    for n in range(50):
        progress.add(Progress("text", text=f"w{n} "))
        await asyncio.sleep(0.02)
    task.cancel()
    await pump.finish()
    # One event per 200 ms of the run, plus the first and the final one (a sleep can run long).
    assert len(seen) <= (loop.time() - started) / 0.2 + 2
    assert "".join(e["text"] for e in seen) == "".join(f"w{n} " for n in range(50))
    assert {e["type"] for e in seen} == {"agent_progress"}
    assert {(e["agent"], e["turn"], e["chat"]) for e in seen} == {("a1", "t1", "direct:nmcp_a")}


async def test_nothing_is_published_while_nothing_changed() -> None:
    seen: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        seen.append(event)

    pump = ProgressPump(_turn(), publish, interval_s=0.01)
    task = asyncio.create_task(pump.run())
    await asyncio.sleep(0.1)
    task.cancel()
    assert seen == []


def test_bounds_hold_and_oldest_thinking_is_dropped() -> None:
    progress = _turn()
    for n in range(40):
        progress.add(Progress("thinking", text=f"[{n:02d}]" + "t" * 1020))
    for _ in range(80):
        progress.add(Progress("text", text="x" * 1024))
    for n in range(MAX_STEPS + 15):
        progress.add(Progress("step", step_id=f"s{n}", label=f"Read f{n}.py"))
    progress.drain_delta()
    view = progress.snapshot()
    assert len(view.thinking.encode()) <= MAX_THINKING_BYTES
    assert "[39]" in view.thinking
    assert "[00]" not in view.thinking
    assert len(view.text.encode()) <= MAX_TEXT_BYTES
    assert len(view.steps) == MAX_STEPS
    assert view.more_steps == 15


def test_a_finished_step_updates_its_running_row() -> None:
    progress = _turn()
    progress.add(Progress("step", step_id="s1", label="Ran npm test"))
    progress.add(Progress("step", step_id="s1", label="Ran npm test", outcome="failed"))
    assert progress.snapshot().steps == [{"id": "s1", "label": "Ran npm test", "outcome": "failed"}]


async def test_final_event_marks_done() -> None:
    progress = _turn()
    seen: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        seen.append(event)

    pump = ProgressPump(progress, publish, interval_s=10)
    progress.add(Progress("text", text="Hello"))
    progress.add(Progress("step", step_id="s1", label="Read a.py", outcome="done"))
    await pump.finish()
    assert seen == [
        {
            "type": "agent_progress", "agent": "a1", "turn": "t1", "chat": "direct:nmcp_a",
            "text": "Hello", "thinking": "",
            "steps": [{"id": "s1", "label": "Read a.py", "outcome": "done"}],
            "more_steps": 0, "part": 1, "html": "", "stable_lines": 0, "asking": None, "done": True,
        }
    ]  # fmt: skip


def test_snapshot_holds_what_was_published_and_the_next_event_continues_it() -> None:
    progress = _turn()
    progress.add(Progress("thinking", text="Let me "))
    progress.add(Progress("text", text="Hel"))
    first = progress.drain_delta()
    progress.add(Progress("thinking", text="look"))
    progress.add(Progress("text", text="lo"))
    progress.add(Progress("step", step_id="s1", label="Read a.py"))
    view = progress.snapshot()
    assert (view.text, view.thinking, view.part) == ("Hel", "Let me ", 1)
    assert first is not None and first.part == 1
    assert (view.turn_id, view.chat_id) == ("t1", "direct:nmcp_a")
    assert view.steps == [{"id": "s1", "label": "Read a.py", "outcome": "running"}]
    delta = progress.drain_delta()
    assert delta is not None
    assert (delta.text, delta.thinking, delta.part) == ("lo", "look", 2)
    assert view.text + delta.text == "Hello"
    assert progress.drain_delta() is None


async def test_a_client_joining_mid_turn_rebuilds_the_text_exactly() -> None:
    progress = _turn()
    seen: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        seen.append(event)

    pump = ProgressPump(progress, publish, interval_s=0.01)
    task = asyncio.create_task(pump.run())
    joined = None
    for n in range(30):
        progress.add(Progress("text", text=f"w{n} "))
        if n == 14:
            joined = progress.snapshot()
        await asyncio.sleep(0.005)
    task.cancel()
    await pump.finish()
    assert joined is not None
    after = [e for e in seen if e["part"] > joined.part]
    parts = [e["part"] for e in seen if e["text"]]
    assert parts == list(range(1, len(parts) + 1))
    assert joined.text + "".join(e["text"] for e in after) == "".join(f"w{n} " for n in range(30))


def _drain(progress: TurnProgress, text: str) -> Any:
    progress.add(Progress("text", text=text))
    return progress.drain_delta()


def test_finished_blocks_are_sent_as_markdown_and_the_open_one_stays_text() -> None:
    progress = _turn()
    first = _drain(progress, "# Plan\n\n| a | b |\n|---|---|\n| 1 | 2")
    assert "<h2>Plan</h2>" in first.html
    assert first.stable_lines == 2
    assert "<table>" not in first.html
    second = _drain(progress, " |\n\nThen")
    assert "<table>" in second.html and "<h2>" not in second.html
    assert second.stable_lines == 6


def test_a_blank_line_inside_an_open_code_fence_does_not_end_a_block() -> None:
    progress = _turn()
    first = _drain(progress, "```py\nx = 1\n\ny = 2\n")
    assert (first.html, first.stable_lines) == ("", 0)
    second = _drain(progress, "```\n\nDone")
    assert 'class="language-py"' in second.html and "<pre" in second.html
    assert second.stable_lines == 6


@pytest.mark.parametrize(
    "inner",
    [
        pytest.param("~~~", id="other-character"),
        pytest.param("``", id="too-short"),
        pytest.param("```` x", id="text-after-the-fence"),
    ],
)
def test_a_line_that_cannot_close_the_fence_keeps_it_open(inner: str) -> None:
    progress = _turn()
    first = _drain(progress, f"````md\n{inner}\n\nstill code\n")
    assert (first.html, first.stable_lines) == ("", 0)
    second = _drain(progress, "````\n\nDone")
    assert "still code" in second.html and "<pre" in second.html
    assert second.stable_lines == 6


def test_a_delta_without_a_finished_block_adds_no_markdown() -> None:
    progress = _turn()
    delta = _drain(progress, "still typing **bo")
    assert (delta.html, delta.stable_lines) == ("", 0)


def test_the_snapshot_holds_the_markdown_published_so_far() -> None:
    progress = _turn()
    first = _drain(progress, "One\n\n")
    second = _drain(progress, "Two\n\nthr")
    view = progress.snapshot()
    assert view.html == first.html + second.html
    assert "<p>One</p>" in view.html and "<p>Two</p>" in view.html
    assert view.stable_lines == second.stable_lines == 4


async def test_the_published_event_carries_the_markdown_and_its_line_count() -> None:
    progress = _turn()
    seen: list[dict[str, Any]] = []

    async def publish(event: dict[str, Any]) -> None:
        seen.append(event)

    progress.add(Progress("text", text="- a\n- b\n\nmore"))
    await ProgressPump(progress, publish).finish()
    assert "<li>a</li>" in seen[0]["html"]
    assert seen[0]["stable_lines"] == 3


def test_written_holds_text_not_yet_sent_to_the_page() -> None:
    progress = _turn()
    progress.add(Progress("text", text="sent "))
    progress.drain_delta()
    progress.add(Progress("text", text="not yet"))
    assert progress.snapshot().text == "sent "
    assert progress.written() == "sent not yet"


def test_a_tool_call_waiting_for_the_person_goes_out_with_the_next_event() -> None:
    p = TurnProgress(agent_id="a", turn_id="t", chat_id="c")
    p.set_asking({"id": "k1", "label": "Run npm test", "detail": "npm test"})
    delta = p.drain_delta()
    assert delta is not None and delta.asking == {
        "id": "k1",
        "label": "Run npm test",
        "detail": "npm test",
    }
    assert p.snapshot().asking == delta.asking
    p.set_asking(None)
    cleared = p.drain_delta()
    assert cleared is not None and cleared.asking is None and p.snapshot().asking is None


def test_a_helper_keeps_whose_steps_are_whose_as_they_end() -> None:
    p = _turn()
    p.add(Progress("step", step_id="h1", label="Helper: Check the app", helper=True))
    p.add(Progress("step", step_id="c1", label="Ran npm test", parent="h1"))
    # Ending a step names only its id, label and outcome.
    p.add(Progress("step", step_id="c1", label="Ran npm test", outcome="done"))
    p.add(Progress("step", step_id="h1", label="Helper: Check the app", outcome="done"))
    assert p.ran_helpers()
    assert p.snapshot().steps == [
        {"id": "h1", "label": "Helper: Check the app", "outcome": "done", "kind": "helper"},
        {"id": "c1", "label": "Ran npm test", "outcome": "done", "parent": "h1"},
    ]


def test_a_helper_started_past_the_step_cap_still_counts_as_run() -> None:
    p = _turn()
    for n in range(MAX_STEPS):
        p.add(Progress("step", step_id=f"s{n}", label=f"Read {n}.txt", outcome="done"))
    p.add(Progress("step", step_id="h1", label="Helper: Check the app", helper=True))
    assert len(p.snapshot().steps) == MAX_STEPS
    assert p.ran_helpers()


def test_steps_still_running_when_the_turn_ends_read_stopped() -> None:
    p = _turn()
    p.add(Progress("step", step_id="s1", label="Read a.txt", outcome="done"))
    p.add(Progress("step", step_id="s2", label="Ran npm test"))
    assert not p.ran_helpers()
    p.drain_delta()
    p.end_running()
    delta = p.drain_delta()
    assert delta is not None
    # The change goes out with the last event, so a live answer does not keep spinning.
    assert delta.steps == [{"id": "s2", "label": "Ran npm test", "outcome": "stopped"}]
    assert [s["outcome"] for s in p.snapshot().steps] == ["done", "stopped"]
