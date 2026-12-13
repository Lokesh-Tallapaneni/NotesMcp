"""A running turn's live progress: bounded in memory, published at most every 200 ms."""

from __future__ import annotations

import asyncio
from typing import Any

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
    task = asyncio.create_task(pump.run())
    for n in range(50):
        progress.add(Progress("text", text=f"w{n} "))
        await asyncio.sleep(0.02)
    task.cancel()
    await pump.finish()
    assert len(seen) <= 7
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
            "more_steps": 0, "done": True,
        }
    ]  # fmt: skip


def test_snapshot_mid_turn_has_everything_so_far() -> None:
    progress = _turn()
    progress.add(Progress("thinking", text="Let me "))
    progress.add(Progress("text", text="Hel"))
    progress.drain_delta()
    progress.add(Progress("thinking", text="look"))
    progress.add(Progress("text", text="lo"))
    progress.add(Progress("step", step_id="s1", label="Read a.py"))
    view = progress.snapshot()
    assert (view.text, view.thinking) == ("Hello", "Let me look")
    assert (view.turn_id, view.chat_id) == ("t1", "direct:nmcp_a")
    assert view.steps == [{"id": "s1", "label": "Read a.py", "outcome": "running"}]
    delta = progress.drain_delta()
    assert delta is not None
    assert (delta.text, delta.thinking) == ("lo", "look")
    assert progress.drain_delta() is None
