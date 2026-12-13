"""Agents this server keeps running, the turns they took, and the loop guard's paused pairs."""

from __future__ import annotations

import json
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
    {"name", "workdir", "permission_mode", "settings", "session_ref", "enabled", "state",
     "last_error"}
)  # fmt: skip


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
    )


def _turn(row: Any) -> StoredTurn:
    return StoredTurn(**{name: row[name] for name in StoredTurn.__slots__})


class AgentSessionsMixin(CacheHost):
    """Rows for ``agent_sessions``; running the agents lives in ``agent_sessions.supervisor``."""

    async def list_managed_agents(self) -> list[StoredManagedAgent]:
        async with self._db.query("SELECT * FROM managed_agents ORDER BY created_at, id") as cur:
            return [_agent(r) async for r in cur]

    async def get_managed_agent(self, agent_id: str) -> StoredManagedAgent | None:
        async with self._db.query("SELECT * FROM managed_agents WHERE id = ?", (agent_id,)) as cur:
            row = await cur.fetchone()
        return _agent(row) if row is not None else None

    async def get_managed_agent_by_name(self, name: str) -> StoredManagedAgent | None:
        async with self._db.query(
            "SELECT * FROM managed_agents WHERE lower(name) = lower(?)", (name,)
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
        values = {
            k: json.dumps(v) if k == "settings" else int(v) if k == "enabled" else v
            for k, v in fields.items()
        }
        at = _now()
        values["updated_at"] = at
        assignments = ", ".join(f"{k} = ?" for k in values)
        await self._db.execute(
            f"UPDATE managed_agents SET {assignments} WHERE id = ?",
            (*values.values(), agent_id),
        )
        return replace(current, **fields, updated_at=at)

    @writes
    async def delete_managed_agent(self, agent_id: str) -> bool:
        await self._db.execute("DELETE FROM agent_turns WHERE agent_id = ?", (agent_id,))
        changed = await self._db.execute("DELETE FROM managed_agents WHERE id = ?", (agent_id,))
        return changed > 0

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

    async def list_working_agent_turns(self) -> list[StoredTurn]:
        async with self._db.query(
            "SELECT * FROM agent_turns WHERE outcome = 'working' ORDER BY id"
        ) as cur:
            return [_turn(r) async for r in cur]

    async def count_agent_turn_attempts(self, agent_id: str, message_id: str) -> int:
        async with self._db.query(
            "SELECT COUNT(*) AS n FROM agent_turns WHERE agent_id = ? AND message_id = ?",
            (agent_id, message_id),
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"]) if row is not None else 0

    @writes
    async def record_pair_reply(self, pair: str) -> int:
        """Count one agent-to-agent reply in ``pair``; returns the count since a person spoke."""
        await self._db.execute(
            "INSERT INTO agent_pair_state (pair, replies) VALUES (?, 1) "
            "ON CONFLICT (pair) DO UPDATE SET replies = agent_pair_state.replies + 1",
            (pair,),
        )
        async with self._db.query(
            "SELECT replies FROM agent_pair_state WHERE pair = ?", (pair,)
        ) as cur:
            row = await cur.fetchone()
        return int(row["replies"]) if row is not None else 0

    @writes
    async def clear_pair_replies(self, pair: str) -> None:
        await self._db.execute("UPDATE agent_pair_state SET replies = 0 WHERE pair = ?", (pair,))

    @writes
    async def set_pair_paused(self, pair: str, paused: bool) -> None:
        """Pause a pair, or resume it, which also restarts its reply count."""
        if paused:
            await self._db.execute(
                "INSERT INTO agent_pair_state (pair, replies, paused_at) VALUES (?, 0, ?) "
                "ON CONFLICT (pair) DO UPDATE SET paused_at = excluded.paused_at",
                (pair, _now()),
            )
        else:
            await self._db.execute(
                "UPDATE agent_pair_state SET paused_at = NULL, replies = 0 WHERE pair = ?", (pair,)
            )

    async def is_pair_paused(self, pair: str) -> bool:
        async with self._db.query(
            "SELECT 1 FROM agent_pair_state WHERE pair = ? AND paused_at IS NOT NULL", (pair,)
        ) as cur:
            return await cur.fetchone() is not None

    async def list_counted_pairs(self) -> dict[str, int]:
        """Running pairs with replies counted since the last reset, and their counts."""
        async with self._db.query(
            "SELECT pair, replies FROM agent_pair_state WHERE replies > 0 AND paused_at IS NULL"
        ) as cur:
            return {str(r["pair"]): int(r["replies"]) async for r in cur}

    async def list_paused_pairs(self) -> list[str]:
        async with self._db.query(
            "SELECT pair FROM agent_pair_state WHERE paused_at IS NOT NULL ORDER BY paused_at"
        ) as cur:
            return [str(r["pair"]) async for r in cur]


__all__ = ["AgentSessionsMixin", "StoredManagedAgent", "StoredTurn"]
