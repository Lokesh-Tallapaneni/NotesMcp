"""Agent groups, the conversations of an agent or group, and an agent's session per conversation.

A conversation is one ``agent_chats`` row. A direct conversation holds one agent; a group
conversation copies its group's members and Approve each / Auto choice, and changing the group
changes all of its conversations, so the chat routing reads the chat alone.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from notesmcp.cache._agent_chat_rows import _CHAT_COLUMNS, NOT_A_RUN, StoredChat, _chat
from notesmcp.cache._agent_chats import AgentChatsMixin
from notesmcp.cache._protocols import writes
from notesmcp.cache._types import chunks
from notesmcp.core.ulid import new_ulid

GROUP_PREFIX = "grp:"


@dataclass(frozen=True, slots=True)
class StoredGroup:
    id: str
    name: str
    mode: str
    created_at: str
    archived_at: str | None
    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class StoredChatSession:
    agent_id: str
    chat_id: str
    session_ref: str
    last_used_at: str
    # session_ref is another conversation's session, copied when this one first starts.
    fork: bool


_LISTED = NOT_A_RUN.format(chat="c.id")
_SESSION_LISTED = NOT_A_RUN.format(chat="agent_chat_sessions.chat_id")


def _prefixed(columns: str, alias: str) -> str:
    return ", ".join(f"{alias}.{c.strip()}" for c in columns.split(","))


class AgentGroupsMixin(AgentChatsMixin):
    """Rows for groups and conversations; the rules live in ``services.agent_conversations``."""

    async def list_agent_groups(self, *, archived: bool = False) -> list[StoredGroup]:
        where = "archived_at IS NOT NULL" if archived else "archived_at IS NULL"
        async with self._db.query(
            f"SELECT id, name, mode, created_at, archived_at FROM agent_groups WHERE {where} "
            "ORDER BY created_at, id"
        ) as cur:
            rows = [dict(r) async for r in cur]
        members = await self._group_members([r["id"] for r in rows])
        return [_group(r, members.get(r["id"], ())) for r in rows]

    async def get_agent_group(self, group_id: str) -> StoredGroup | None:
        async with self._db.query(
            "SELECT id, name, mode, created_at, archived_at FROM agent_groups WHERE id = ?",
            (group_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        members = await self._group_members([group_id])
        return _group(dict(row), members.get(group_id, ()))

    async def _group_members(self, group_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        if not group_ids:
            return {}
        marks = ", ".join("?" for _ in group_ids)
        found: dict[str, list[str]] = {}
        async with self._db.query(
            f"SELECT group_id, prefix FROM agent_group_members WHERE group_id IN ({marks}) "
            "ORDER BY prefix",
            tuple(group_ids),
        ) as cur:
            async for r in cur:
                found.setdefault(str(r["group_id"]), []).append(str(r["prefix"]))
        return {k: tuple(v) for k, v in found.items()}

    async def get_chat_groups(self, chat_ids: Sequence[str]) -> dict[str, str]:
        """The group each of ``chat_ids`` belongs to, where it belongs to one."""
        groups: dict[str, str] = {}
        for part in chunks(chat_ids):
            async with self._db.query(
                "SELECT chat_id, group_id FROM agent_chat_groups "
                f"WHERE chat_id IN ({', '.join('?' for _ in part)})",
                part,
            ) as cur:
                groups.update({str(r["chat_id"]): str(r["group_id"]) async for r in cur})
        return groups

    async def get_agent_group_names(self, group_ids: Sequence[str]) -> dict[str, str]:
        """Each existing group's name among ``group_ids``, in one read per chunk."""
        names: dict[str, str] = {}
        for part in chunks(group_ids):
            async with self._db.query(
                f"SELECT id, name FROM agent_groups WHERE id IN ({', '.join('?' for _ in part)})",
                part,
            ) as cur:
                names.update({str(r["id"]): str(r["name"]) async for r in cur})
        return names

    async def get_chat_group(self, chat_id: str) -> str | None:
        async with self._db.query(
            "SELECT group_id FROM agent_chat_groups WHERE chat_id = ?", (chat_id,)
        ) as cur:
            row = await cur.fetchone()
        return str(row["group_id"]) if row is not None else None

    @writes
    async def create_agent_group(
        self, name: str, members: Sequence[str], *, mode: str, now: str
    ) -> StoredGroup:
        group_id = f"{GROUP_PREFIX}{new_ulid()}"
        await self._db.execute(
            "INSERT INTO agent_groups (id, name, mode, created_at) VALUES (?, ?, ?, ?)",
            (group_id, name, mode, now),
        )
        await self._set_group_members(group_id, members)
        group = await self.get_agent_group(group_id)
        assert group is not None
        return group

    @writes
    async def update_agent_group(
        self,
        group_id: str,
        *,
        name: str | None = None,
        mode: str | None = None,
        members: Sequence[str] | None = None,
        archived_at: str | None = None,
        restore: bool = False,
    ) -> StoredGroup | None:
        """Change the group and, for mode and members, every conversation of it."""
        db = self._db
        if await self.get_agent_group(group_id) is None:
            return None
        if name is not None:
            await db.execute("UPDATE agent_groups SET name = ? WHERE id = ?", (name, group_id))
        if mode is not None:
            await db.execute("UPDATE agent_groups SET mode = ? WHERE id = ?", (mode, group_id))
            await db.execute(
                "UPDATE agent_chats SET mode = ? WHERE id IN "
                "(SELECT chat_id FROM agent_chat_groups WHERE group_id = ?)",
                (mode, group_id),
            )
        if archived_at is not None or restore:
            await db.execute(
                "UPDATE agent_groups SET archived_at = ? WHERE id = ?",
                (None if restore else archived_at, group_id),
            )
        if members is not None:
            await self._set_group_members(group_id, members)
            for chat_id in await self.list_group_chat_ids(group_id):
                await self.set_chat_members(chat_id, members)
        return await self.get_agent_group(group_id)

    async def _set_group_members(self, group_id: str, members: Sequence[str]) -> None:
        keep = list(dict.fromkeys(members))
        await self._db.execute("DELETE FROM agent_group_members WHERE group_id = ?", (group_id,))
        for prefix in keep:
            await self._db.execute(
                "INSERT INTO agent_group_members (group_id, prefix) VALUES (?, ?)",
                (group_id, prefix),
            )

    async def list_group_chat_ids(self, group_id: str) -> list[str]:
        async with self._db.query(
            "SELECT chat_id FROM agent_chat_groups WHERE group_id = ?", (group_id,)
        ) as cur:
            return [str(r["chat_id"]) async for r in cur]

    @writes
    async def create_direct_conversation(
        self, prefix: str, *, title: str | None, now: str
    ) -> StoredChat:
        """Another conversation with one agent, beside its earlier ones (always Auto)."""
        chat_id = f"direct:{prefix}:{new_ulid()}"
        await self._db.execute(
            "INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at) "
            "VALUES (?, 'direct', ?, 'auto', ?, ?)",
            (chat_id, title, now, now),
        )
        await self.set_chat_members(chat_id, [prefix])
        chat = await self.get_chat(chat_id)
        assert chat is not None
        return chat

    @writes
    async def create_group_conversation(
        self, group_id: str, *, title: str | None, now: str
    ) -> StoredChat | None:
        """Another conversation of the group, with its members and mode."""
        group = await self.get_agent_group(group_id)
        if group is None:
            return None
        chat_id = f"group:{new_ulid()}"
        await self._db.execute(
            "INSERT INTO agent_chats (id, kind, name, mode, created_at, last_activity_at) "
            "VALUES (?, 'group', ?, ?, ?, ?)",
            (chat_id, title, group.mode, now, now),
        )
        await self.set_chat_members(chat_id, group.members)
        await self._db.execute(
            "INSERT INTO agent_chat_groups (chat_id, group_id) VALUES (?, ?)", (chat_id, group_id)
        )
        chat = await self.get_chat(chat_id)
        assert chat is not None
        return chat

    async def list_direct_conversations(
        self, prefix: str, *, archived: bool = False
    ) -> list[StoredChat]:
        """One agent's conversations with the person, the latest activity first."""
        where = "c.archived_at IS NOT NULL" if archived else "c.archived_at IS NULL"
        async with self._db.query(
            f"SELECT {_prefixed(_CHAT_COLUMNS, 'c')} FROM agent_chats c "
            "JOIN agent_chat_members m ON m.chat_id = c.id "
            f"WHERE c.kind = 'direct' AND m.prefix = ? AND {where} AND {_LISTED} "
            "ORDER BY c.last_activity_at DESC, c.id DESC",
            (prefix,),
        ) as cur:
            return [_chat(r) async for r in cur]

    async def list_member_conversations(
        self, prefix: str, *, archived: bool = False
    ) -> list[StoredChat]:
        """One agent's direct and pair chats, the latest activity first."""
        where = "c.archived_at IS NOT NULL" if archived else "c.archived_at IS NULL"
        async with self._db.query(
            f"SELECT {_prefixed(_CHAT_COLUMNS, 'c')} FROM agent_chats c "
            "JOIN agent_chat_members m ON m.chat_id = c.id "
            f"WHERE c.kind IN ('direct', 'pair') AND m.prefix = ? AND {where} AND {_LISTED} "
            "ORDER BY c.last_activity_at DESC, c.id DESC",
            (prefix,),
        ) as cur:
            return [_chat(r) async for r in cur]

    async def count_conversations(self) -> tuple[dict[str, int], dict[str, int]]:
        """How many open conversations each agent (direct and pair, by prefix) and each group
        has, for the Agents and Groups lists, which show only the latest chats."""
        async with self._db.query(
            "SELECT m.prefix AS k, COUNT(*) AS n FROM agent_chat_members m JOIN agent_chats c "
            "ON c.id = m.chat_id WHERE c.archived_at IS NULL AND c.kind IN ('direct', 'pair') "
            f"AND {_LISTED} GROUP BY m.prefix"
        ) as cur:
            by_member = {str(r["k"]): int(r["n"]) async for r in cur}
        async with self._db.query(
            "SELECT g.group_id AS k, COUNT(*) AS n FROM agent_chat_groups g JOIN agent_chats c "
            "ON c.id = g.chat_id WHERE c.archived_at IS NULL GROUP BY g.group_id"
        ) as cur:
            by_group = {str(r["k"]): int(r["n"]) async for r in cur}
        return by_member, by_group

    async def list_group_conversations(
        self, group_id: str, *, archived: bool = False
    ) -> list[StoredChat]:
        where = "c.archived_at IS NOT NULL" if archived else "c.archived_at IS NULL"
        async with self._db.query(
            f"SELECT {_prefixed(_CHAT_COLUMNS, 'c')} FROM agent_chats c "
            "JOIN agent_chat_groups g ON g.chat_id = c.id "
            f"WHERE g.group_id = ? AND {where} "
            "ORDER BY c.last_activity_at DESC, c.id DESC",
            (group_id,),
        ) as cur:
            return [_chat(r) async for r in cur]

    async def get_latest_direct_conversation(self, prefix: str) -> StoredChat | None:
        """The conversation a message to the agent with no chat named goes to."""
        found = await self.list_direct_conversations(prefix)
        return found[0] if found else None

    async def get_chat_session(self, agent_id: str, chat_id: str) -> StoredChatSession | None:
        async with self._db.query(
            "SELECT agent_id, chat_id, session_ref, fork, last_used_at FROM agent_chat_sessions "
            "WHERE agent_id = ? AND chat_id = ?",
            (agent_id, chat_id),
        ) as cur:
            row = await cur.fetchone()
        return _session(row) if row is not None else None

    async def get_latest_chat_session(self, agent_id: str) -> StoredChatSession | None:
        """The agent's most recently used session, which a remembering conversation forks."""
        async with self._db.query(
            "SELECT agent_id, chat_id, session_ref, fork, last_used_at FROM agent_chat_sessions "
            f"WHERE agent_id = ? AND fork = 0 AND {_SESSION_LISTED} "
            "ORDER BY last_used_at DESC LIMIT 1",
            (agent_id,),
        ) as cur:
            row = await cur.fetchone()
        return _session(row) if row is not None else None

    @writes
    async def save_chat_session(
        self, agent_id: str, chat_id: str, session_ref: str, *, now: str, fork: bool = False
    ) -> None:
        """The agent's own session in the chat, or with ``fork`` the one it copies first."""
        await self._db.execute(
            "INSERT INTO agent_chat_sessions (agent_id, chat_id, session_ref, fork, last_used_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (agent_id, chat_id) DO UPDATE SET "
            "session_ref = excluded.session_ref, fork = excluded.fork, "
            "last_used_at = excluded.last_used_at",
            (agent_id, chat_id, session_ref, int(fork), now),
        )

    @writes
    async def delete_chat_sessions(self, agent_id: str) -> None:
        """Drop the agent's sessions, as when it moves to another runtime."""
        await self._db.execute("DELETE FROM agent_chat_sessions WHERE agent_id = ?", (agent_id,))


def _group(row: dict[str, object], members: tuple[str, ...]) -> StoredGroup:
    return StoredGroup(
        id=str(row["id"]),
        name=str(row["name"]),
        mode=str(row["mode"]),
        created_at=str(row["created_at"]),
        archived_at=None if row["archived_at"] is None else str(row["archived_at"]),
        members=members,
    )


def _session(row: object) -> StoredChatSession:
    r = dict(row)  # type: ignore[call-overload]
    return StoredChatSession(
        agent_id=str(r["agent_id"]),
        chat_id=str(r["chat_id"]),
        session_ref=str(r["session_ref"]),
        last_used_at=str(r["last_used_at"]),
        fork=bool(r["fork"]),
    )
