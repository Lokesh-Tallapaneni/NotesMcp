"""The status the person sees for each message to an agent, derived from facts already stored."""

from __future__ import annotations

from dataclasses import replace

import pytest

from notesmcp.cache import StoredChatMessage, StoredTurn
from notesmcp.services.agent_chats import StatusView, message_status

NOW = "2026-12-13T10:00:00+00:00"
ROW = StoredChatMessage(
    id="m1", chat_id="direct:amy", post_id="m1", from_prefix="__local__", to_prefix="amy",
    reply_to=None, body="hi", created_at=NOW, acked_at=None, mentions=None, held=None,
    edited_by=None, notice=False, seq=1, delivered_at=None,
)  # fmt: skip
TURN = StoredTurn(
    id="t1", agent_id="ag1", message_id="m1", peer="__local__", attempt=1, outcome="working",
    reply_message_id=None, error=None, started_at=NOW, ended_at=None,
)  # fmt: skip


def _status(
    row: StoredChatMessage = ROW,
    *,
    turn: StoredTurn | None = None,
    agent_state: str | None = "idle",
    chat_paused: bool = False,
    replied: bool = False,
    paused_by_you: bool = False,
) -> StatusView:
    return message_status(
        row,
        turn=turn,
        agent_state=agent_state,
        chat_paused=chat_paused,
        replied=replied,
        paused_by_you=paused_by_you,
    )


def test_status_waiting_for_approval() -> None:
    assert _status(replace(ROW, held="approval")) == StatusView("waiting_for_approval", None)


def test_status_not_sent() -> None:
    assert _status(replace(ROW, held="declined")) == StatusView("not_sent", None)


def test_status_queued() -> None:
    assert _status(agent_state="working") == StatusView("queued", None)


@pytest.mark.parametrize(
    ("state", "reason"), [("stopped", "Stopped"), ("failed", "Stopped after an error")]
)
def test_status_waiting_names_the_agent_state(state: str, reason: str) -> None:
    assert _status(agent_state=state) == StatusView("waiting", reason)


def test_status_waiting_out_a_usage_limit() -> None:
    assert _status(agent_state="limited") == StatusView("waiting", "Usage limit")


def test_status_waiting_on_a_paused_chat() -> None:
    assert _status(chat_paused=True) == StatusView("waiting", "Paused after replies in a row")
    assert _status(chat_paused=True, paused_by_you=True) == StatusView("waiting", "Paused by you")


@pytest.mark.parametrize("state", ["idle", "starting", None])
def test_status_sent(state: str | None) -> None:
    assert _status(agent_state=state) == StatusView("sent", None)


def test_status_read_while_its_turn_works() -> None:
    assert _status(turn=TURN, agent_state="working") == StatusView("read", None)


def test_status_read_when_a_self_run_agent_drained_it() -> None:
    assert _status(replace(ROW, acked_at=NOW), agent_state=None) == StatusView("read", None)


def test_status_answered() -> None:
    done = replace(TURN, outcome="done", reply_message_id="r1", ended_at=NOW)
    assert _status(replace(ROW, acked_at=NOW), turn=done) == StatusView("answered", None)


def test_status_answered_by_a_self_run_agent() -> None:
    row = replace(ROW, acked_at=NOW)
    assert _status(row, agent_state=None, replied=True) == StatusView("answered", None)


def test_no_reply_turn_reads_as_read() -> None:
    done = replace(TURN, outcome="done", reply_message_id=None, ended_at=NOW)
    assert _status(replace(ROW, acked_at=NOW), turn=done) == StatusView("read", None)


@pytest.mark.parametrize("outcome", ["failed", "timed_out"])
def test_status_failed(outcome: str) -> None:
    ended = replace(TURN, outcome=outcome, error="the agent stopped answering", ended_at=NOW)
    row = replace(ROW, acked_at=NOW)
    assert _status(row, turn=ended) == StatusView("failed", "the agent stopped answering")


def test_failed_turn_with_a_retry_pending_is_not_failed() -> None:
    ended = replace(TURN, outcome="timed_out", error="hung", ended_at=NOW)
    assert _status(turn=ended) == StatusView("sent", None)
