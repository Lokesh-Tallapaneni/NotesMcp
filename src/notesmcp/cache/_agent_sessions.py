"""Agents this server keeps running, the turns they took, and the loop guard's paused pairs."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes
from notesmcp.core.errors import ConflictError
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_AGENT_FIELDS = frozenset(
    {"name", "runtime", "workdir", "permission_mode", "settings", "session_ref", "enabled",
     "state", "last_error", "resume_at"}
)  # fmt: skip
# Every read of an agent carries its status row.
_SELECT_AGENT = (
    "SELECT a.*, s.state_since, s.resume_at FROM managed_agents a "
    "LEFT JOIN managed_agent_status s ON s.agent_id = a.id"
)


@dataclass(frozen=True, slots=True)
class StoredManagedAgent:
    id: str
    name: str
    runtime: str
    workdir: str
    permission_mode: str
    key_prefix: str
    settings: dict[str, Any]
    session_ref: str | None
    enabled: bool
    state: str
    last_error: str | None
    created_at: str
    updated_at: str
    # When it entered ``state``; when a usage limit lets it answer again (state "limited").
    state_since: str | None = None
    resume_at: str | None = None

    @property
    def role(self) -> str | None:
        """What the person said this agent does ("Writes and runs tests"); None when unset."""
        role = self.settings.get("role")
        return role if isinstance(role, str) and role else None


@dataclass(frozen=True, slots=True)
class ReplyTurn:
    """What a chat shows about the turn that wrote an answer."""

    steps: int
    attempt: int
    # Whole seconds from the turn's start to its end; None when it has no end.
    took_s: int | None = None
    # Why the turn ended early, if it did (the answer is then what was written by then).
    error: str | None = None


@dataclass(frozen=True, slots=True)
class StoredTurn:
    id: str
    agent_id: str
    message_id: str
    peer: str
    attempt: int
    outcome: str
    reply_message_id: str | None
    error: str | None
    started_at: str
    ended_at: str | None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _seconds_between(start: object, end: object) -> int | None:
    if start is None or end is None:
        return None
    took = datetime.fromisoformat(str(end)) - datetime.fromisoformat(str(start))
    return max(0, round(took.total_seconds()))


def _agent(row: Any) -> StoredManagedAgent:
    return StoredManagedAgent(
        id=str(row["id"]),
        name=str(row["name"]),
        runtime=str(row["runtime"]),
        workdir=str(row["workdir"]),
        permission_mode=str(row["permission_mode"]),
        key_prefix=str(row["key_prefix"]),
        settings=json.loads(row["settings"]),
        session_ref=row["session_ref"],
        enabled=bool(row["enabled"]),
        state=str(row["state"]),
        last_error=row["last_error"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        state_since=row["state_since"],
        resume_at=row["resume_at"],
    )


def _turn(row: Any) -> StoredTurn:
    return StoredTurn(**{name: row[name] for name in StoredTurn.__slots__})


class AgentSessionsMixin(CacheHost):
    """Rows for ``agent_sessions``; running the agents lives in ``agent_sessions.supervisor``."""

    async def list_managed_agents(self) -> list[StoredManagedAgent]:
        async with self._db.query(f"{_SELECT_AGENT} ORDER BY a.created_at, a.id") as cur:
            return [_agent(r) async for r in cur]

    async def has_managed_agents(self) -> bool:
        async with self._db.query("SELECT 1 FROM managed_agents LIMIT 1") as cur:
            return await cur.fetchone() is not None

    async def get_managed_agent(self, agent_id: str) -> StoredManagedAgent | None:
        async with self._db.query(f"{_SELECT_AGENT} WHERE a.id = ?", (agent_id,)) as cur:
            row = await cur.fetchone()
        return _agent(row) if row is not None else None

    async def get_managed_agent_by_name(self, name: str) -> StoredManagedAgent | None:
        async with self._db.query(
            f"{_SELECT_AGENT} WHERE lower(a.name) = lower(?)", (name,)
        ) as cur:
            row = await cur.fetchone()
        return _agent(row) if row is not None else None

    @writes
    async def add_managed_agent(
        self,
        *,
        agent_id: str,
        name: str,
        runtime: str,
        workdir: str,
        permission_mode: str,
        key_prefix: str,
        settings: dict[str, Any],
    ) -> StoredManagedAgent:
        """A new agent starts stopped; the supervisor starts it."""
        if await self.get_managed_agent_by_name(name) is not None:
            raise ConflictError(f"an agent named {name!r} already exists", details={"name": name})
        at = _now()
        await self._db.execute(
            "INSERT INTO managed_agents (id, name, runtime, workdir, permission_mode, key_prefix, "
            "settings, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (agent_id, name, runtime, workdir, permission_mode, key_prefix, json.dumps(settings),
             at, at),
        )  # fmt: skip
        found = await self.get_managed_agent(agent_id)
        assert found is not None
        return found

    @writes
    async def update_managed_agent(
        self, agent_id: str, /, **fields: Any
    ) -> StoredManagedAgent | None:
        """Change the named columns; the name stays unique in any case."""
        unknown = set(fields) - _AGENT_FIELDS
        if unknown:
            raise ValueError(f"unknown managed agent fields: {sorted(unknown)}")
        current = await self.get_managed_agent(agent_id)
        if current is None:
            return None
        if "name" in fields:
            other = await self.get_managed_agent_by_name(fields["name"])
            if other is not None and other.id != agent_id:
                raise ConflictError(
                    f"an agent named {fields['name']!r} already exists",
                    details={"name": fields["name"]},
                )
        at = _now()
        status: dict[str, Any] = {}
        if "state" in fields or "resume_at" in fields:
            # A state change restarts the clock; a resume time lasts only for its state.
            status = {
                "state_since": at if "state" in fields else current.state_since or at,
                "resume_at": fields.pop("resume_at", None),
            }
            await self._db.execute(
                "INSERT INTO managed_agent_status (agent_id, state_since, resume_at) "
                "VALUES (?, ?, ?) ON CONFLICT (agent_id) DO UPDATE SET "
                "state_since = excluded.state_since, resume_at = excluded.resume_at",
                (agent_id, status["state_since"], status["resume_at"]),
            )
        values = {
            k: json.dumps(v) if k == "settings" else int(v) if k == "enabled" else v
            for k, v in fields.items()
        }
        values["updated_at"] = at
        assignments = ", ".join(f"{k} = ?" for k in values)
        await self._db.execute(
            f"UPDATE managed_agents SET {assignments} WHERE id = ?",
            (*values.values(), agent_id),
        )
        return replace(current, **fields, **status, updated_at=at)

    @writes
    async def delete_managed_agent(self, agent_id: str) -> bool:
        await self._db.execute("DELETE FROM agent_turns WHERE agent_id = ?", (agent_id,))
        changed = await self._db.execute("DELETE FROM managed_agents WHERE id = ?", (agent_id,))
        return changed > 0

    @writes
    async def delete_agent_turn(self, turn_id: str) -> None:
        """Forget a turn that never ran (refused by a usage limit); its message links go with it."""
        await self._db.execute("DELETE FROM agent_turns WHERE id = ?", (turn_id,))

    @writes
    async def add_agent_turn(
        self,
        agent_id: str,
        *,
        message_id: str,
        peer: str,
        attempt: int,
        prune_ended_before: str | None = None,
    ) -> StoredTurn:
        """Start a turn; turns that ended before ``prune_ended_before`` are dropped."""
        turn = StoredTurn(
            id=new_ulid(),
            agent_id=agent_id,
            message_id=message_id,
            peer=peer,
            attempt=attempt,
            outcome="working",
            reply_message_id=None,
            error=None,
            started_at=_now(),
            ended_at=None,
        )
        await self._db.execute(
            "INSERT INTO agent_turns (id, agent_id, message_id, peer, attempt, outcome, "
            "started_at) "
            "VALUES (?, ?, ?, ?, ?, 'working', ?)",
            (turn.id, agent_id, message_id, peer, attempt, turn.started_at),
        )
        await self._db.execute(
            "INSERT INTO agent_turn_messages (turn_id, message_id) VALUES (?, ?)",
            (turn.id, message_id),
        )
        if prune_ended_before is not None:
            await self._db.execute(
                "DELETE FROM agent_turns WHERE ended_at IS NOT NULL AND ended_at < ?",
                (prune_ended_before,),
            )
        return turn

    @writes
    async def update_agent_turn(
        self,
        turn_id: str,
        *,
        outcome: str,
        reply_message_id: str | None = None,
        error: str | None = None,
    ) -> None:
        """End a turn with its outcome."""
        await self._db.execute(
            "UPDATE agent_turns SET outcome = ?, reply_message_id = ?, error = ?, ended_at = ? "
            "WHERE id = ?",
            (outcome, reply_message_id, error, _now(), turn_id),
        )

    async def list_agent_turns(
        self, agent_id: str, *, after: str | None, limit: int
    ) -> list[StoredTurn]:
        """Newest first; ``after`` is the last id of the previous page."""
        sql = "SELECT * FROM agent_turns WHERE agent_id = ?"
        params: tuple[Any, ...] = (agent_id,)
        if after is not None:
            sql += " AND id < ?"
            params += (after,)
        async with self._db.query(f"{sql} ORDER BY id DESC LIMIT ?", (*params, limit)) as cur:
            return [_turn(r) async for r in cur]

    async def find_agent_turn_at(
        self, agent_id: str, moment: str, *, chat_id: str
    ) -> StoredTurn | None:
        """The agent's turn on a message in ``chat_id`` that was running at ``moment``, if any;
        its turns in other chats run at the same time and are never it."""
        async with self._db.query(
            "SELECT t.* FROM agent_turns t "
            "JOIN agent_message_chat c ON c.message_id = t.message_id "
            "WHERE t.agent_id = ? AND c.chat_id = ? AND t.started_at <= ? "
            "AND (t.ended_at IS NULL OR t.ended_at >= ?) ORDER BY t.started_at DESC LIMIT 1",
            (agent_id, chat_id, moment, moment),
        ) as cur:
            row = await cur.fetchone()
        return _turn(row) if row is not None else None

    async def list_agent_turns_ended_since(self, since: str) -> list[StoredTurn]:
        """Every agent's turns that ended at or after ``since``."""
        async with self._db.query(
            "SELECT * FROM agent_turns WHERE ended_at IS NOT NULL AND ended_at >= ?", (since,)
        ) as cur:
            return [_turn(r) async for r in cur]

    async def list_working_agent_turns(self) -> list[StoredTurn]:
        async with self._db.query(
            "SELECT * FROM agent_turns WHERE outcome = 'working' ORDER BY id"
        ) as cur:
            return [_turn(r) async for r in cur]

    async def list_agent_turn_errors(self, agent_id: str, message_id: str) -> list[str | None]:
        """The error each earlier turn of this agent on ``message_id`` ended with (None: none)."""
        async with self._db.query(
            "SELECT error FROM agent_turns WHERE agent_id = ? AND message_id = ?",
            (agent_id, message_id),
        ) as cur:
            rows = await cur.fetchall()
        return [row["error"] for row in rows]

    async def has_agent_answered_in_chat(self, agent_id: str, chat_id: str, *, since: str) -> bool:
        """Whether a turn of this agent on a message in ``chat_id`` finished from ``since`` on."""
        async with self._db.query(
            "SELECT 1 FROM agent_turns t JOIN agent_message_chat c ON c.message_id = t.message_id "
            "WHERE t.agent_id = ? AND c.chat_id = ? AND t.outcome = 'done' AND t.started_at >= ? "
            "LIMIT 1",
            (agent_id, chat_id, since),
        ) as cur:
            return await cur.fetchone() is not None

    @writes
    async def link_turn_messages(self, turn_id: str, message_ids: Sequence[str]) -> None:
        """Record every message one turn answers (a combined turn answers several)."""
        for message_id in message_ids:
            await self._db.execute(
                "INSERT INTO agent_turn_messages (turn_id, message_id) VALUES (?, ?) "
                "ON CONFLICT DO NOTHING",
                (turn_id, message_id),
            )

    async def list_turn_message_ids(self, turn_id: str) -> list[str]:
        async with self._db.query(
            "SELECT message_id FROM agent_turn_messages WHERE turn_id = ? ORDER BY message_id",
            (turn_id,),
        ) as cur:
            return [str(r["message_id"]) async for r in cur]

    async def get_latest_turns(self, message_ids: Sequence[str]) -> dict[str, StoredTurn]:
        """The newest turn that took each message, for the messages any turn took."""
        if not message_ids:
            return {}
        marks = ", ".join("?" for _ in message_ids)
        async with self._db.query(
            "SELECT l.message_id AS taken, t.* FROM agent_turn_messages l "
            "JOIN agent_turns t ON t.id = l.turn_id "
            f"WHERE l.message_id IN ({marks}) ORDER BY t.id",
            list(message_ids),
        ) as cur:
            return {str(r["taken"]): _turn(r) async for r in cur}

    @writes
    async def set_turn_steps(self, turn_id: str, steps: Sequence[Mapping[str, str]]) -> None:
        await self._db.execute(
            "INSERT INTO agent_turn_steps (turn_id, steps) VALUES (?, ?) "
            "ON CONFLICT (turn_id) DO UPDATE SET steps = excluded.steps",
            (turn_id, json.dumps(list(steps))),
        )

    async def get_reply_turns(self, reply_ids: Sequence[str]) -> dict[str, ReplyTurn]:
        """The turn behind each of these answers, for answers a managed agent wrote."""
        if not reply_ids:
            return {}
        marks = ", ".join("?" for _ in reply_ids)
        async with self._db.query(
            "SELECT t.reply_message_id AS reply, t.attempt, t.started_at, t.ended_at, t.error, "
            "s.steps "
            "FROM agent_turns t "
            "LEFT JOIN agent_turn_steps s ON s.turn_id = t.id "
            f"WHERE t.reply_message_id IN ({marks})",
            list(reply_ids),
        ) as cur:
            return {
                str(r["reply"]): ReplyTurn(
                    steps=len(json.loads(r["steps"])) if r["steps"] is not None else 0,
                    attempt=int(r["attempt"]),
                    took_s=_seconds_between(r["started_at"], r["ended_at"]),
                    error=r["error"],
                )
                async for r in cur
            }

    async def get_reply_steps(self, reply_id: str) -> list[dict[str, str]]:
        """The stored steps of the turn that wrote an answer; empty when it kept none."""
        async with self._db.query(
            "SELECT s.steps FROM agent_turns t JOIN agent_turn_steps s ON s.turn_id = t.id "
            "WHERE t.reply_message_id = ?",
            (reply_id,),
        ) as cur:
            row = await cur.fetchone()
        return [dict(step) for step in json.loads(row["steps"])] if row is not None else []

    async def get_turn_steps(self, turn_id: str) -> list[dict[str, str]]:
        async with self._db.query(
            "SELECT steps FROM agent_turn_steps WHERE turn_id = ?", (turn_id,)
        ) as cur:
            row = await cur.fetchone()
        return [dict(step) for step in json.loads(row["steps"])] if row is not None else []


__all__ = ["AgentSessionsMixin", "ReplyTurn", "StoredManagedAgent", "StoredTurn"]
