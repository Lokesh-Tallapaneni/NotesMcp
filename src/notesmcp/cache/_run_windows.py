"""When agents worked on automations' runs, so that what they changed then starts no other run.

A run's agent may ask another agent, whose changes are the run's too. The walk goes from the turns
that read a run's prompt to what those agents sent meanwhile, and on. It is done here rather than
in one recursive query because an agent run outside this server has no turns: when its work ends is
worked out from times, which the two databases compute differently.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any, Final, NamedTuple

from notesmcp.cache._automation_rows import RunWindow
from notesmcp.storage.contract import Database

# How far back turns are followed: a message can wait days for approval or for its reader.
_CHAIN: Final = timedelta(days=7)
# An agent run outside this server has this long for what it was asked, from its last sign of it.
_ASKED: Final = timedelta(days=1)
# Once it answered, or when the message only answers one of its own, it may still finish up.
_CLOSING: Final = timedelta(hours=1)
# The person on this computer, who is no agent (``agents.chat_routing.LOOPBACK_PREFIX``).
_OWNER: Final = "__local__"
# Sessions without a key share one name in the record log (``keyless_mcp_actor``).
_KEYLESS: Final = "mcp-"
_KEYLESS_LABEL: Final = "MCP session"


class _Work(NamedTuple):
    prefix: str
    start: datetime
    end: datetime | None


async def read_run_windows(db: Database, since: str) -> list[RunWindow]:
    """Each agent's work on runs that was not over by ``since``, with the names its key is logged
    under."""
    first = datetime.fromisoformat(since)
    async with db.query(
        "SELECT a.key_prefix, t.started_at, t.ended_at FROM automation_run_prompts p "
        "JOIN agent_turn_messages l ON l.message_id = p.message_id "
        "JOIN agent_turns t ON t.id = l.turn_id "
        "JOIN managed_agents a ON a.id = t.agent_id "
        "WHERE t.ended_at IS NULL OR t.ended_at >= ?",
        ((first - _CHAIN).isoformat(),),
    ) as cur:
        fresh = {_work(r["key_prefix"], r["started_at"], r["ended_at"]) async for r in cur}
    found = set(fresh)
    while fresh:
        fresh = await _asked_during(db, fresh) - found
        found |= fresh
    kept = sorted((w for w in found if w.end is None or w.end >= first), key=lambda w: w[:2])
    labels = await _labels(db, {w.prefix for w in kept})
    return [
        RunWindow(
            prefix=w.prefix,
            label=labels.get(w.prefix, _KEYLESS_LABEL if w.prefix.startswith(_KEYLESS) else None),
            started_at=w.start.isoformat(),
            ended_at=w.end.isoformat() if w.end else None,
        )
        for w in kept
    ]


def _work(prefix: Any, start: Any, end: Any) -> _Work:
    return _Work(
        str(prefix),
        datetime.fromisoformat(str(start)),
        datetime.fromisoformat(str(end)) if end else None,
    )


async def _asked_during(db: Database, works: Collection[_Work]) -> set[_Work]:
    """The work of the agents that ``works`` sent a message to while they went on."""
    senders = sorted({w.prefix for w in works})
    marks = ", ".join("?" for _ in senders)
    by_sender: dict[str, list[_Work]] = {}
    for w in works:
        by_sender.setdefault(w.prefix, []).append(w)
    found: set[_Work] = set()
    async with db.query(
        "SELECT m.from_prefix, m.to_prefix, m.created_at, m.acked_at, d.delivered_at, "
        "t.started_at, t.ended_at, (SELECT MAX(r.created_at) FROM agent_messages r "
        "WHERE r.from_prefix = m.to_prefix AND r.created_at >= m.created_at "
        "AND r.reply_to = m.id) AS answered_at, "
        "(SELECT q.from_prefix FROM agent_messages q WHERE q.id = m.reply_to) AS answers "
        "FROM agent_messages m "
        "LEFT JOIN managed_agents a ON a.key_prefix = m.to_prefix "
        "LEFT JOIN agent_turn_messages l ON l.message_id = m.id "
        "LEFT JOIN agent_turns t ON t.id = l.turn_id "
        "LEFT JOIN agent_message_deliveries d ON d.message_id = m.id "
        f"WHERE m.from_prefix IN ({marks}) AND m.created_at >= ? "
        "AND (t.id IS NOT NULL OR (a.id IS NULL "
        # The person's key is no agent, and a message that waits for approval was not sent.
        "AND m.to_prefix <> ? AND NOT EXISTS (SELECT 1 FROM api_keys k "
        "WHERE k.prefix = m.to_prefix AND k.kind = 'person') "
        "AND NOT EXISTS (SELECT 1 FROM agent_message_chat c "
        "WHERE c.message_id = m.id AND c.held IS NOT NULL)))",
        (*senders, min(w.start for w in works).isoformat(), _OWNER),
    ) as cur:
        async for r in cur:
            sent = datetime.fromisoformat(str(r["created_at"]))
            if not any(
                w.start <= sent and (w.end is None or sent <= w.end)
                for w in by_sender[str(r["from_prefix"])]
            ):
                continue
            if r["started_at"] is not None:
                found.add(_work(r["to_prefix"], r["started_at"], r["ended_at"]))
                continue
            signs = [datetime.fromisoformat(str(r[c]))
                     for c in ("acked_at", "delivered_at", "answered_at") if r[c]]  # fmt: skip
            closing = r["answered_at"] is not None or r["answers"] == r["to_prefix"]
            end = max([sent, *signs]) + (_CLOSING if closing else _ASKED)
            found.add(_Work(str(r["to_prefix"]), sent, end))
    return found


async def _labels(db: Database, prefixes: Collection[str]) -> dict[str, str]:
    if not prefixes:
        return {}
    marks = ", ".join("?" for _ in prefixes)
    async with db.query(
        f"SELECT prefix, label FROM api_keys WHERE prefix IN ({marks})", sorted(prefixes)
    ) as cur:
        return {str(r["prefix"]): str(r["label"]) async for r in cur}
