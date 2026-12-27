# ruff: noqa: E501
"""The Agents page's wording, run in node (agentsessions.js, agentchatwords.js and agentchats.js after ds.js)."""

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
        "state_text": "Running",
        "last_error": None,
        "paused": [],
        "attach_command": None,
        "working_since": None,
    }
    base.update(over)
    return base


def sessions(expression: str) -> Any:
    return run_ds(expression, extra=("agentsessions.js", "agentchatwords.js", "agentchats.js"))


def line(v: dict[str, Any]) -> str:
    return str(sessions(f"NM.agentSessions.stateLine({json.dumps(v)}, {NOW})"))


def test_idle_line_names_runtime_state_and_mode() -> None:
    assert line(view()) == "Claude Code · Running · Read only"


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


def test_toasts_name_the_action_and_the_agent() -> None:
    got = sessions(
        "['start','stop','restart'].map(function (a) { return NM.agentSessions.toastText(a, 'Planner'); })"
    )
    assert got == ["Started: Planner", "Stopped: Planner", "Restarted: Planner"]


def test_the_stop_button_says_it_stops_the_agent_not_one_answer() -> None:
    got = sessions("['start','stop','restart'].map(NM.agentSessions.label)")
    assert got == ["Start", "Stop agent", "Restart"]


def status(recipients: list[dict[str, Any]]) -> str:
    return str(sessions(f"NM.agentChats.statusLine({json.dumps(recipients)})"))


def to(name: str, state: str, reason: str | None = None) -> dict[str, Any]:
    return {"message_id": name, "prefix": name, "name": name, "status": state, "reason": reason}


def test_one_recipient_status_is_a_word_and_a_failure_gives_the_reason() -> None:
    assert status([to("Planner", "answered")]) == "Answered"
    assert status([to("Planner", "failed", "it stopped responding")]) == (
        "Failed: it stopped responding"
    )


def test_a_stopped_message_reads_as_your_choice_not_a_failure() -> None:
    assert status([to("Planner", "stopped")]) == "Stopped by you"
    got = status([to("Planner", "stopped"), to("Builder", "answered")])
    assert got == "Stopped for Planner · answered by Builder"


def test_several_recipients_are_named_per_status_worst_first() -> None:
    got = status([to("Planner", "read"), to("Builder", "queued"), to("Critic", "read")])
    assert got == "Queued for Builder · read by Planner, Critic"


def test_list_preview_names_who_spoke_in_a_group_and_you_in_a_direct_chat() -> None:
    chats = [
        {"kind": "group", "preview": "ship it", "preview_author": "Planner", "members": []},
        {"kind": "direct", "preview": "status?", "preview_author": "You", "members": []},
        {"kind": "direct", "preview": None, "preview_author": None, "members": []},
    ]
    got = sessions(f"{json.dumps(chats)}.map(NM.agentChats.previewText)")
    assert got == ["Planner: ship it", "You: status?", "No messages yet"]


def test_list_preview_shows_what_an_agent_waits_for_while_it_waits() -> None:
    planner = {"name": "Planner", "waiting_for": "Waiting for Coder"}
    chats = [
        {"kind": "direct", "preview": "on it", "preview_author": None, "members": [planner]},
        {"kind": "group", "preview": "ship it", "preview_author": "You", "members": [planner]},
    ]
    got = sessions(f"{json.dumps(chats)}.map(NM.agentChats.previewText)")
    assert got == ["Waiting for Coder", "Planner: Waiting for Coder"]


def test_waiting_badge_counts_what_needs_you() -> None:
    assert sessions("[0, 1, 3].map(NM.agentChats.waitingText)") == [
        "",
        "1 to approve",
        "3 to approve",
    ]


def test_starting_line_counts_the_time() -> None:
    starting = view(state="starting", state_text="Starting", state_since="2026-12-12T10:00:30Z")
    assert line(starting) == "Claude Code · Starting 0:12 · Read only"


def test_a_slow_start_says_so() -> None:
    slow = view(state="starting", state_text="Starting", state_since="2026-12-12T09:59:50Z")
    assert line(slow) == "Claude Code · Starting 0:52, longer than usual · Read only"


def test_a_usage_limit_says_when_it_ends() -> None:
    limited = view(state="limited", state_text="Usage limit", resume_at="2026-12-14T14:30:00Z")
    at = sessions("NM.clockIn(new Date('2026-12-14T14:30:00Z'))")
    assert line(limited) == f"Claude Code · Usage limit until {at} · Read only"


def test_a_usage_limit_without_a_reset_time_says_only_that() -> None:
    limited = view(state="limited", state_text="Usage limit", resume_at=None)
    assert line(limited) == "Claude Code · Usage limit · Read only"


def no_answer(statuses: list[str], minutes: float) -> str:
    post = {
        "created_at": "2026-12-15T10:00:00Z",
        "recipients": [to(f"a{i}", s) for i, s in enumerate(statuses)],
    }
    now = f"Date.parse('2026-12-15T10:00:00Z') + {minutes * 60_000}"
    return str(sessions(f"NM.agentChats.noAnswer({json.dumps(post)}, {now})"))


def test_a_message_says_how_long_it_has_gone_unanswered() -> None:
    assert no_answer(["queued"], 12) == " · no answer for 12 min"
    assert no_answer(["sent"], 5) == " · no answer for 5 min"
    assert no_answer(["waiting"], 135) == " · no answer for 2 h 15 min"


def test_a_short_wait_or_an_answered_message_says_nothing_more() -> None:
    assert no_answer(["queued"], 4.9) == ""
    assert no_answer(["read"], 30) == ""
    assert no_answer(["answered", "queued"], 30) == " · no answer for 30 min"
    assert no_answer(["answered"], 30) == ""
    assert no_answer(["failed"], 30) == ""


def notice(n: dict[str, Any]) -> str:
    return str(run_ds(f"NM.agentNotices.text({json.dumps(n)})", extra=("agentnotices.js",)))


def test_an_answer_notice_names_the_agent_and_starts_the_answer() -> None:
    got = notice(
        {"kind": "answer", "author": "Builder", "text": "## Done\n\nThe **build** passes."}
    )
    assert got == "Builder answered: Done"


def test_an_approval_notice_says_who_the_message_is_for() -> None:
    n = {
        "kind": "approval",
        "author": "Builder",
        "to": ["Reviewer", "Critic"],
        "text": "\n\nplease review",
    }
    assert notice(n) == "Builder wants to send to Reviewer, Critic: please review"


def test_an_ask_notice_names_the_agent_and_the_tool_call() -> None:
    got = notice({"kind": "ask", "author": "Builder", "text": "Run npm test", "post": "k1"})
    assert got == "Builder asks to: Run npm test"


def test_a_long_first_line_is_cut_to_fit_a_toast() -> None:
    got = notice({"kind": "answer", "author": "Builder", "text": "word " * 40})
    assert got.startswith("Builder answered: word word") and got.endswith("…")
    assert len(got) <= len("Builder answered: ") + 81


def test_a_mode_note_says_when_the_runtime_runs_commands_without_asking() -> None:
    hermes = {"runtime_label": "Hermes Agent", "asks_before_commands": False}
    claude = {"runtime_label": "Claude Code", "asks_before_commands": True}
    note = sessions(f"NM.agentSessions.modeNote('edit', {json.dumps(hermes)})")
    assert note == (
        "It may edit files in the working folder, without asking, but not the folder's agent or git "
        "settings. Hermes Agent runs commands "
        "and code without asking, so this does not stop it from running them."
    )
    assert "without asking, so" not in sessions(
        f"NM.agentSessions.modeNote('edit', {json.dumps(claude)})"
    )
    assert "does not stop it" not in sessions(
        f"NM.agentSessions.modeNote('full', {json.dumps(hermes)})"
    )
    assert sessions(f"NM.agentSessions.modeNote('ask', {json.dumps(hermes)})").endswith(
        "Hermes Agent runs commands and code without asking, so it asks you only before file edits."
    )


def test_the_model_shows_by_its_name_from_the_providers_list() -> None:
    models = [{"id": "haiku", "name": "Haiku 5.5", "description": ""}]
    assert (
        sessions(f"NM.agentSessions.modelName({json.dumps({'model': 'haiku', 'models': models})})")
        == "Haiku 5.5"
    )
    assert (
        sessions(f"NM.agentSessions.modelName({json.dumps({'model': 'opus-x', 'models': models})})")
        == "opus-x"
    )
    assert (
        sessions(f"NM.agentSessions.modelName({json.dumps({'model': None, 'models': models})})")
        == "Default model"
    )
