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

# A turn that ended this long before what is looked at is not followed further.
_CHAIN: Final = timedelta(days=1)
# An agent run outside this server may go on after it read or answered a message.
_AFTER_LAST_SIGN: Final = timedelta(hours=1)
# One that has not read the message yet: long enough for it to come back to it.
_UNREAD: Final = timedelta(days=1)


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
            label=labels.get(w.prefix),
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
    found: set[_Work] = set()
    async with db.query(
        "SELECT m.from_prefix, m.to_prefix, m.created_at, m.acked_at, d.delivered_at, "
        "t.started_at, t.ended_at, (SELECT MAX(r.created_at) FROM agent_messages r "
        "WHERE r.from_prefix = m.to_prefix AND r.created_at >= m.created_at "
        "AND r.reply_to = m.id) AS answered_at FROM agent_messages m "
        "LEFT JOIN managed_agents a ON a.key_prefix = m.to_prefix "
        "LEFT JOIN agent_turn_messages l ON l.message_id = m.id "
        "LEFT JOIN agent_turns t ON t.id = l.turn_id "
        "LEFT JOIN agent_message_deliveries d ON d.message_id = m.id "
        f"WHERE m.from_prefix IN ({marks}) AND m.created_at >= ? "
        "AND (t.id IS NOT NULL OR (a.id IS NULL "
        # The person's key is no agent, and a message that waits for approval was not sent.
        "AND EXISTS (SELECT 1 FROM api_keys k WHERE k.prefix = m.to_prefix AND k.kind = 'agent') "
        "AND NOT EXISTS (SELECT 1 FROM agent_message_chat c "
        "WHERE c.message_id = m.id AND c.held IS NOT NULL)))",
        (*senders, min(w.start for w in works).isoformat()),
    ) as cur:
        async for r in cur:
            sent = datetime.fromisoformat(str(r["created_at"]))
            if not any(
                w.prefix == r["from_prefix"]
                and w.start <= sent
                and (w.end is None or sent <= w.end)
                for w in works
            ):
                continue
            if r["started_at"] is not None:
                found.add(_work(r["to_prefix"], r["started_at"], r["ended_at"]))
                continue
            signs = [datetime.fromisoformat(str(r[c]))
                     for c in ("acked_at", "delivered_at", "answered_at") if r[c]]  # fmt: skip
            end = max(signs) + _AFTER_LAST_SIGN if signs else sent + _UNREAD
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
