"""An in-process stand-in for a runtime, scripted per agent, for supervisor and service tests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from notesmcp.agent_sessions.runtime import (
    Progress,
    ProgressSink,
    RuntimeConfig,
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
    start_error: TurnError | None = None
    configs: list[RuntimeConfig] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    progress: list[Progress] = field(default_factory=list)
    stopped: int = 0
    turn: int = 0
    on_stop: Callable[[], object] | None = None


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

    def start(self) -> None:
        if self._script.start_error is not None:
            raise self._script.start_error
        self._alive = True
        self._ref = self._ref or f"s-{len(self._script.configs)}"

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
        self._alive = False
        self._script.stopped += 1
