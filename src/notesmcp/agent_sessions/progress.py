"""A running turn's live progress, kept in memory and published to clients as it grows.

The runtime thread adds pieces; the worker's pump sends what was added since the last event at
most every ``interval_s``, each numbered by ``part``. A client that joins mid-turn reads
``snapshot()``, which holds what the events up to its ``part`` carried, and applies only the
events after it. Nothing here is stored: once the turn ends the answer and the step list are.

Finished blocks of the answer (up to a blank line outside a code fence) are also sent as rendered
markdown, so tables and lists do not jump when the answer ends; ``stable_lines`` says how many
lines of the text that markdown covers, and the open block after it is shown as plain text.
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final

from notesmcp.agent_sessions.runtime import Progress
from notesmcp.services.markdown import render_markdown

MAX_TEXT_BYTES: Final = 64 * 1024
MAX_THINKING_BYTES: Final = 32 * 1024
MAX_STEPS: Final = 200
INTERVAL_S: Final = 0.2

Publish = Callable[[dict[str, Any]], Awaitable[None]]
Step = dict[str, str]


@dataclass(frozen=True, slots=True)
class ProgressView:
    """What a turn's published events carried, up to and including event ``part``."""

    agent_id: str
    turn_id: str
    chat_id: str
    text: str
    thinking: str
    steps: list[Step]
    more_steps: int
    part: int
    # The finished blocks of ``text`` as markdown, and how many of its lines they cover.
    html: str = ""
    stable_lines: int = 0
    # The tool call waiting for the person's Allow or Deny: id, label and detail.
    asking: Step | None = None


@dataclass(frozen=True, slots=True)
class ProgressDelta:
    """What a turn added since the last delta: appended text and thinking, changed steps."""

    text: str
    thinking: str
    steps: list[Step]
    more_steps: int
    part: int
    # Blocks finished since the last delta, as markdown; ``stable_lines`` counts from the start.
    html: str = ""
    stable_lines: int = 0
    # Every delta carries the waiting tool call, or None once it is answered.
    asking: Step | None = None


_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def _stable_lines(text: str) -> int:
    """How many whole lines of ``text`` end in a blank line outside a code fence.

    A fence closes only on the same character, at least as long, with nothing after it
    (CommonMark), so a shorter or ``~~~`` line inside a ```` block stays code.
    """
    stable, opener = 0, ""
    for n, line in enumerate(text.split("\n")[:-1]):
        fence = _FENCE.match(line)
        if not opener:
            if fence:
                opener = fence.group(1)
            elif not line.strip():
                stable = n + 1
        elif (
            fence
            and fence.group(1)[0] == opener[0]
            and len(fence.group(1)) >= len(opener)
            and not line[fence.end() :].strip()
        ):
            opener = ""
    return stable


def _tail(text: str, size: int) -> str:
    """The last ``size`` UTF-8 bytes of ``text``."""
    data = text.encode("utf-8")
    return text if len(data) <= size else data[-size:].decode("utf-8", errors="ignore")


def _head(text: str, size: int) -> str:
    data = text.encode("utf-8")
    return text if len(data) <= size else data[:size].decode("utf-8", errors="ignore")


class TurnProgress:
    """One running turn's progress; ``add`` is called from the runtime's thread."""

    def __init__(self, *, agent_id: str, turn_id: str, chat_id: str) -> None:
        self.agent_id = agent_id
        self.turn_id = turn_id
        self.chat_id = chat_id
        self._lock = threading.Lock()
        self._text = ""
        self._thinking = ""
        self._steps: dict[str, Step] = {}
        self._more_steps = 0
        # Kept apart from the steps, which drop what comes past MAX_STEPS.
        self._ran_helpers = False
        self._new_text = ""
        self._new_thinking = ""
        self._changed: list[str] = []
        self._more_changed = False
        self._part = 0
        self._sent_text = ""
        self._sent_thinking = ""
        self._html = ""
        self._stable_lines = 0
        self._asking: Step | None = None
        self._asking_changed = False

    def add(self, progress: Progress) -> None:
        with self._lock:
            if progress.kind == "text":
                room = MAX_TEXT_BYTES - len(self._text.encode("utf-8"))
                piece = _head(progress.text, max(room, 0))
                self._text += piece
                self._new_text += piece
            elif progress.kind == "thinking":
                # The newest thinking matters most; the oldest is dropped past the cap.
                self._thinking = _tail(self._thinking + progress.text, MAX_THINKING_BYTES)
                self._new_thinking = _tail(self._new_thinking + progress.text, MAX_THINKING_BYTES)
            else:
                self._ran_helpers = self._ran_helpers or progress.helper
                self._add_step(progress)

    def _add_step(self, progress: Progress) -> None:
        step_id = progress.step_id
        if step_id not in self._steps and len(self._steps) >= MAX_STEPS:
            self._more_steps += 1
            self._more_changed = True
            return
        known = self._steps.get(step_id)
        if known is not None:
            # An update changes how the step reads, never whose step it is.
            known.update(label=progress.label, outcome=progress.outcome)
            self._mark_changed(step_id)
            return
        step = {"id": step_id, "label": progress.label, "outcome": progress.outcome}
        if progress.helper:
            step["kind"] = "helper"
        if progress.parent:
            step["parent"] = progress.parent
        self._steps[step_id] = step
        self._mark_changed(step_id)

    def _mark_changed(self, step_id: str) -> None:
        if step_id not in self._changed:
            self._changed.append(step_id)

    def end_running(self) -> None:
        """The turn ended: a step still running never finished, so it is shown as stopped."""
        with self._lock:
            for step_id, step in self._steps.items():
                if step["outcome"] == "running":
                    step["outcome"] = "stopped"
                    self._mark_changed(step_id)

    def ran_helpers(self) -> bool:
        """Whether the agent started a helper agent in this turn."""
        with self._lock:
            return self._ran_helpers

    def set_asking(self, asking: Step | None) -> None:
        """Show (or clear) the tool call waiting for the person; it is sent with the next event."""
        with self._lock:
            self._asking = dict(asking) if asking is not None else None
            self._asking_changed = True

    def written(self) -> str:
        """All the answer text the runtime has reported, sent to the page or not yet."""
        with self._lock:
            return self._text

    def snapshot(self) -> ProgressView:
        with self._lock:
            return ProgressView(
                agent_id=self.agent_id,
                turn_id=self.turn_id,
                chat_id=self.chat_id,
                text=self._sent_text,
                thinking=self._sent_thinking,
                steps=[dict(s) for s in self._steps.values()],
                more_steps=self._more_steps,
                part=self._part,
                html=self._html,
                stable_lines=self._stable_lines,
                asking=dict(self._asking) if self._asking is not None else None,
            )

    def drain_delta(self) -> ProgressDelta | None:
        """What changed since the last call, numbered one past it, or None when nothing did.

        Only the pump calls this, so the markdown is rendered outside the lock: the runtime
        thread keeps adding meanwhile, and that text goes in the next delta.
        """
        with self._lock:
            if not (
                self._new_text
                or self._new_thinking
                or self._changed
                or self._more_changed
                or self._asking_changed
            ):
                return None
            text, thinking, new_text, new_thinking = (
                self._text, self._thinking, self._new_text, self._new_thinking
            )  # fmt: skip
            steps = [dict(self._steps[s]) for s in self._changed]
            more_steps = self._more_steps
            self._new_text, self._new_thinking = "", ""
            self._changed, self._more_changed = [], False
            self._asking_changed = False
            asking = dict(self._asking) if self._asking is not None else None
        stable = _stable_lines(text)
        html = ""
        if stable > self._stable_lines:
            lines = text.split("\n")
            html = render_markdown("\n".join(lines[self._stable_lines : stable]))
        with self._lock:
            self._part += 1
            self._sent_text, self._sent_thinking = text, thinking
            self._html += html
            self._stable_lines = max(stable, self._stable_lines)
            return ProgressDelta(
                text=new_text,
                thinking=new_thinking,
                steps=steps,
                more_steps=more_steps,
                part=self._part,
                html=html,
                stable_lines=self._stable_lines,
                asking=asking,
            )


class ProgressPump:
    """Publishes a turn's ``agent_progress`` events, at most one every ``interval_s``."""

    def __init__(
        self, progress: TurnProgress, publish: Publish, *, interval_s: float = INTERVAL_S
    ) -> None:
        self.progress = progress
        self._publish = publish
        self._interval_s = interval_s

    async def run(self) -> None:
        """Publish while the turn runs; cancel it when the turn ends, then call ``finish``."""
        while True:
            await asyncio.sleep(self._interval_s)
            await self._flush(done=False)

    async def flush_now(self) -> None:
        """Publish now rather than at the next tick: a tool call waits for the person."""
        await self._flush(done=False)

    async def finish(self) -> None:
        """Publish what is left, marked done, so clients replace the progress with the answer."""
        await self._flush(done=True)

    async def _flush(self, *, done: bool) -> None:
        delta = self.progress.drain_delta()
        if delta is None and not done:
            return
        p = self.progress
        await self._publish(
            {
                "type": "agent_progress",
                "agent": p.agent_id,
                "turn": p.turn_id,
                "chat": p.chat_id,
                "text": delta.text if delta else "",
                "thinking": delta.thinking if delta else "",
                "steps": delta.steps if delta else [],
                "more_steps": delta.more_steps if delta else p.snapshot().more_steps,
                "part": delta.part if delta else p.snapshot().part,
                "html": delta.html if delta else "",
                "stable_lines": delta.stable_lines if delta else p.snapshot().stable_lines,
                "asking": delta.asking if delta and not done else None,
                "done": done,
            }
        )


__all__ = [
    "INTERVAL_S",
    "MAX_STEPS",
    "MAX_TEXT_BYTES",
    "MAX_THINKING_BYTES",
    "ProgressDelta",
    "ProgressPump",
    "ProgressView",
    "TurnProgress",
]
