"""A running turn's live progress, kept in memory and published to clients as it grows.

The runtime thread adds pieces; the worker's pump sends what was added since the last event at
most every ``interval_s``, each numbered by ``part``. A client that joins mid-turn reads
``snapshot()``, which holds what the events up to its ``part`` carried, and applies only the
events after it. Nothing here is stored: once the turn ends the answer and the step list are.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final

from notesmcp.agent_sessions.runtime import Progress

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


@dataclass(frozen=True, slots=True)
class ProgressDelta:
    """What a turn added since the last delta: appended text and thinking, changed steps."""

    text: str
    thinking: str
    steps: list[Step]
    more_steps: int
    part: int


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
        self._new_text = ""
        self._new_thinking = ""
        self._changed: list[str] = []
        self._more_changed = False
        self._part = 0
        self._sent_text = ""
        self._sent_thinking = ""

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
                self._add_step(progress)

    def _add_step(self, progress: Progress) -> None:
        step_id = progress.step_id
        if step_id not in self._steps and len(self._steps) >= MAX_STEPS:
            self._more_steps += 1
            self._more_changed = True
            return
        self._steps[step_id] = {
            "id": step_id, "label": progress.label, "outcome": progress.outcome,
        }  # fmt: skip
        if step_id not in self._changed:
            self._changed.append(step_id)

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
            )

    def drain_delta(self) -> ProgressDelta | None:
        """What changed since the last call, numbered one past it, or None when nothing did."""
        with self._lock:
            if not (self._new_text or self._new_thinking or self._changed or self._more_changed):
                return None
            self._part += 1
            self._sent_text, self._sent_thinking = self._text, self._thinking
            delta = ProgressDelta(
                text=self._new_text,
                thinking=self._new_thinking,
                steps=[dict(self._steps[s]) for s in self._changed],
                more_steps=self._more_steps,
                part=self._part,
            )
            self._new_text, self._new_thinking = "", ""
            self._changed, self._more_changed = [], False
            return delta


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
