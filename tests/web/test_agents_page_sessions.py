# ruff: noqa: E501
"""The Running agents section's wording, run in node (agentsessions.js after ds.js)."""

from __future__ import annotations

import json
from typing import Any

from tests.web.test_ds_helpers import pytestmark, run_ds  # noqa: F401

NOW = "Date.parse('2026-12-12T10:00:42Z')"


def view(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "a1",
        "name": "Planner",
        "runtime": "claude",
        "runtime_label": "Claude Code",
        "permission_mode": "read-only",
        "state": "idle",
        "state_text": "Waiting for messages",
        "last_error": None,
        "paused": [],
        "attach_command": None,
        "working_since": None,
    }
    base.update(over)
    return base


def sessions(expression: str) -> Any:
    return run_ds(expression, extra=("agentsessions.js",))


def line(v: dict[str, Any]) -> str:
    return str(sessions(f"NM.agentSessions.stateLine({json.dumps(v)}, {NOW})"))


def test_idle_line_names_runtime_state_and_mode() -> None:
    assert line(view()) == "Claude Code · Waiting for messages · Read only"


def test_working_line_counts_the_time() -> None:
    working = view(
        state="working", state_text="Answering a message", working_since="2026-12-12T10:00:00Z"
    )
    assert line(working) == "Claude Code · Answering a message 0:42 · Read only"


def test_failed_line_gives_the_reason() -> None:
    failed = view(
        runtime_label="Hermes Agent",
        state="failed",
        state_text="Stopped after an error",
        last_error="it stopped responding",
        permission_mode="edit",
    )
    assert (
        line(failed)
        == "Hermes Agent · Stopped after an error: it stopped responding · Can edit files"
    )


def test_elapsed_reads_like_a_clock() -> None:
    assert sessions("[5, 42, 65, 3600 + 63].map(NM.agentSessions.elapsed)") == [
        "0:05",
        "0:42",
        "1:05",
        "1:01:03",
    ]


def test_main_action_follows_the_state() -> None:
    states = ["stopped", "starting", "idle", "working", "failed"]
    got = sessions(
        "["
        + ",".join(f"NM.agentSessions.mainAction({json.dumps(view(state=s))})" for s in states)
        + "]"
    )
    assert got == ["start", "stop", "stop", "stop", "restart"]


def test_paused_thread_line_names_both_agents() -> None:
    v = view(paused=[{"pair": "a|b", "peer": "b", "peer_name": "Builder"}])
    got = sessions(
        f"NM.agentSessions.pausedLine({json.dumps(v)}, {json.dumps(v['paused'][0])}, 20)"
    )
    assert got == "Planner ↔ Builder paused after 20 replies"


def test_turn_outcomes_are_sentences() -> None:
    turns = [
        {
            "outcome": "done",
            "started_at": "2026-12-12T10:00:00Z",
            "ended_at": "2026-12-12T10:00:12Z",
            "error": None,
        },
        {
            "outcome": "timed_out",
            "started_at": "2026-12-12T10:00:00Z",
            "ended_at": "2026-12-12T10:02:00Z",
            "error": "x",
        },
        {
            "outcome": "failed",
            "started_at": "2026-12-12T10:00:00Z",
            "ended_at": "2026-12-12T10:00:01Z",
            "error": "it stopped unexpectedly",
        },
        {
            "outcome": "working",
            "started_at": "2026-12-12T10:00:00Z",
            "ended_at": None,
            "error": None,
        },
    ]
    got = sessions(
        f"{json.dumps(turns)}.map(function (t) {{ return NM.agentSessions.outcome(t, {NOW}); }})"
    )
    assert got == [
        "Answered in 0:12",
        "Stopped responding after 2:00",
        "Failed: it stopped unexpectedly",
        "Answering for 0:42",
    ]


def test_toasts_name_the_action_and_the_agent() -> None:
    got = sessions(
        "['start','stop','restart'].map(function (a) { return NM.agentSessions.toastText(a, 'Planner'); })"
    )
    assert got == ["Started: Planner", "Stopped: Planner", "Restarted: Planner"]
