"""An in-process stand-in for a runtime, scripted per agent, for supervisor and service tests."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from notesmcp.agent_sessions.runtime import (
    ModelChoice,
    Progress,
    ProgressSink,
    RuntimeConfig,
    ToolAsk,
    ToolAsker,
    TurnError,
    TurnResult,
)

Behaviour = Callable[[str, int], TurnResult | str]


@dataclass
class Script:
    """What every fake runtime of one agent does; ``turn`` counts turns across restarts.

    ``progress`` is reported to the turn's sink before each answer; ``on_stop`` runs inside
    ``stop`` (on the stopping thread), so a test can hold a session's shutdown open.
    """

    behaviour: Behaviour = field(default=lambda text, n: f"re:{text}")
    # Raised by start(): a TurnError as a runtime reports one, or anything a runtime could leak.
    start_error: Exception | None = None
    configs: list[RuntimeConfig] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    progress: list[Progress] = field(default_factory=list)
    stopped: int = 0
    # Sessions alive now, and the most alive at once (the agent's conversation limit).
    running: int = 0
    most_running: int = 0
    # How long ``start`` takes (a real CLI takes seconds before it answers).
    start_s: float = 0.0
    # When set, ``start`` waits for it, so a test can hold a session part way through starting.
    start_gate: threading.Event | None = None
    # Starts that have returned (a cancelled caller does not stop the start's thread).
    starts: int = 0
    turn: int = 0
    on_stop: Callable[[], object] | None = None
    # Set by ``InterruptibleRuntime.interrupt``; a behaviour waits on it to model a long turn.
    interrupted: threading.Event = field(default_factory=threading.Event)
    # False models a runtime whose interrupt never ends the turn.
    honour_interrupt: bool = True
    # What ``SwitchingRuntime.switch`` was given: (permission mode, model).
    switches: list[tuple[str, str | None]] = field(default_factory=list)
    # The person's asker the worker gave a ``SwitchingRuntime``; a behaviour calls it to ask.
    asker: ToolAsker | None = None
    # The process the fake's usage readings cover (a real one, such as the test's own).
    pid: int | None = None


class FakeRuntime:
    def __init__(self, config: RuntimeConfig, script: Script) -> None:
        self._script = script
        self._ref = config.session_ref
        self._alive = False
        script.configs.append(config)

    @property
    def session_ref(self) -> str | None:
        return self._ref

    @property
    def alive(self) -> bool:
        return self._alive

    @property
    def pid(self) -> int | None:
        return self._script.pid if self._alive else None

    def start(self) -> None:
        if self._script.start_error is not None:
            raise self._script.start_error
        time.sleep(self._script.start_s)
        gate = self._script.start_gate
        if gate is not None:
            gate.wait(20)
        self._alive = True
        self._script.running += 1
        self._script.most_running = max(self._script.most_running, self._script.running)
        self._ref = self._ref or f"s-{len(self._script.configs)}"
        self._script.starts += 1

    def run_turn(
        self, text: str, *, idle_s: float, cap_s: float, on_progress: ProgressSink | None = None
    ) -> TurnResult:
        self._script.turn += 1
        self._script.texts.append(text)
        for piece in self._script.progress if on_progress is not None else ():
            on_progress(piece)
        out = self._script.behaviour(text, self._script.turn)
        if isinstance(out, TurnResult):
            return out
        return TurnResult(text=out, session_ref=self._ref)

    def stop(self) -> None:
        if self._script.on_stop is not None:
            self._script.on_stop()
        if self._alive:
            self._script.running -= 1
        self._alive = False
        self._script.stopped += 1


class InterruptibleRuntime(FakeRuntime):
    """A fake that can stop its turn, like Claude Code or Hermes."""

    def interrupt(self) -> None:
        if self._script.honour_interrupt:
            self._script.interrupted.set()


class SwitchingRuntime(InterruptibleRuntime):
    """A fake that lists models and takes a new mode or model live, like Claude Code."""

    def models(self) -> tuple[ModelChoice, ...]:
        return (ModelChoice("fast", "Fast", "Quick answers"), ModelChoice("deep", "Deep"))

    def switch(self, *, permission_mode: str, model: str | None) -> None:
        self._script.switches.append((permission_mode, model))

    def set_asker(self, asker: ToolAsker | None) -> None:
        self._script.asker = asker


def asks_first(script: Script) -> Behaviour:
    """Each turn asks the person before "Run npm test" and answers with what they said."""

    def behaviour(text: str, n: int) -> str:
        assert script.asker is not None
        answer = script.asker(ToolAsk("Run npm test", "npm test"))
        return "allowed" if answer.allow else f"denied: {answer.reason}"

    return behaviour


def stop_when_asked(script: Script, first_turns: int = 1) -> Behaviour:
    """Turns up to ``first_turns`` run until interrupted, later ones answer at once."""

    def behaviour(text: str, n: int) -> str:
        if n <= first_turns:
            script.interrupted.wait(20)
            script.interrupted.clear()
            raise TurnError("stopped", "stopped by you")
        return f"re:{text}"

    return behaviour
