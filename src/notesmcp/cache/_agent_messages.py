"""Agent messaging storage: the ``agents`` roster and the ``agent_messages`` log."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_MESSAGE_COLUMNS = "id, from_prefix, to_prefix, reply_to, body, created_at, acked_at"
_AGENT_COLUMNS = "prefix, display_name, registered_at, last_seen_at"
# Prefixes whose API key no longer authenticates (revoked or expired at ``?``).
_DEAD_KEYS_SQL = (
    "SELECT prefix FROM api_keys WHERE revoked_at IS NOT NULL "
    "OR (expires_at IS NOT NULL AND expires_at <= ?)"
)
# Rows waiting for the owner's approval, or declined, never reach an agent (agent chats).
_DELIVERABLE = (
    "agent_messages.id NOT IN (SELECT message_id FROM agent_message_chat WHERE held IS NOT NULL)"
)

# Reads order by insertion (seq, taken under the write lock), never by id: ids minted by two
# processes (stdio and --web) do not sort in writing order.
_ORDERED = "JOIN agent_message_order o ON o.message_id = agent_messages.id"
_SEQ_OF = "(SELECT seq FROM agent_message_order WHERE message_id = ?)"
# The counter's first value sits above every sequence and read mark left, like migration 0065.
_NEXT_SEQ = (
    "INSERT INTO agent_message_seq (id, last_seq) SELECT 1, MAX(n) + 1 FROM ("
    "SELECT COALESCE(MAX(seq), 0) AS n FROM agent_message_order "
    "UNION ALL SELECT COALESCE(MAX(seen_seq), 0) FROM agent_chat_seen) AS marks WHERE TRUE "
    "ON CONFLICT (id) DO UPDATE SET last_seq = agent_message_seq.last_seq + 1"
)
# Written before a cursor message; a cursor pruned meanwhile falls back to id order.
_BEFORE = (
    f"(o.seq < {_SEQ_OF} OR (NOT EXISTS (SELECT 1 FROM agent_messages WHERE id = ?) AND id < ?))"
)
# Declined by the person: never delivered or acked, so out of the cap and pruned like read ones.
_DECLINED = "SELECT message_id FROM agent_message_chat WHERE held = 'declined'"
# Unread rows of one pair that still count against its cap (waiting for approval counts).
_PAIR_PENDING = (
    "SELECT COUNT(*) FROM agent_messages WHERE to_prefix = ? AND from_prefix = ? "
    f"AND acked_at IS NULL AND id NOT IN ({_DECLINED})"
)


class AgentMessagesMixin(CacheHost):
    """Rows in and out; the rules (caps, waits, wake-ups) stay in ``agents.messaging``."""

    @writes
    async def upsert_agent(self, prefix: str, display_name: str, now: str) -> dict[str, Any]:
        """Register ``prefix`` or rename it, marking it seen; returns its row."""
        db = self._db
        await db.execute(
            "INSERT INTO agents (prefix, display_name, registered_at, last_seen_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(prefix) DO UPDATE SET "
            "display_name = excluded.display_name, last_seen_at = excluded.last_seen_at",
            (prefix, display_name, now, now),
        )
        async with db.query(
            f"SELECT {_AGENT_COLUMNS} FROM agents WHERE prefix = ?", (prefix,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            raise RuntimeError(f"agent row {prefix!r} vanished after upsert")
        return dict(row)

    @writes
    async def set_agent_card(self, prefix: str, about: str | None, now: str) -> None:
        """Store what ``prefix`` says it does, or forget it when ``about`` is None."""
        if about is None:
            await self._db.execute("DELETE FROM agent_cards WHERE prefix = ?", (prefix,))
            return
        await self._db.execute(
            "INSERT INTO agent_cards (prefix, about, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(prefix) DO UPDATE SET about = excluded.about, "
            "updated_at = excluded.updated_at",
            (prefix, about, now),
        )

    async def list_agent_cards(self) -> dict[str, str]:
        """What each agent says it does, by prefix (only agents that said something)."""
        async with self._db.query("SELECT prefix, about FROM agent_cards") as cur:
            return {str(r["prefix"]): str(r["about"]) async for r in cur}

    @writes
    async def stamp_agent_seen(self, prefix: str, at: str) -> None:
        await self._db.execute("UPDATE agents SET last_seen_at = ? WHERE prefix = ?", (at, prefix))

    async def get_agent(self, prefix: str) -> dict[str, Any] | None:
        async with self._db.query(
            f"SELECT {_AGENT_COLUMNS} FROM agents WHERE prefix = ?", (prefix,)
        ) as cur:
            row = await cur.fetchone()
        return None if row is None else dict(row)

    async def list_agent_names(self, prefixes: list[str]) -> dict[str, str]:
        """Display names of the registered agents among ``prefixes``, in one read."""
        if not prefixes:
            return {}
        marks = ", ".join("?" for _ in prefixes)
        async with self._db.query(
            f"SELECT prefix, display_name FROM agents WHERE prefix IN ({marks})", prefixes
        ) as cur:
            return {str(r["prefix"]): str(r["display_name"]) async for r in cur}

    async def has_agent(self, prefix: str) -> bool:
        async with self._db.query(
            "SELECT 1 FROM agents WHERE prefix = ? LIMIT 1", (prefix,)
        ) as cur:
            return await cur.fetchone() is not None

    async def has_dead_api_key(self, prefix: str, now: str) -> bool:
        """Whether ``prefix`` belongs to an API key revoked, or expired by ``now``."""
        async with self._db.query(
            f"SELECT 1 FROM ({_DEAD_KEYS_SQL}) WHERE prefix = ? LIMIT 1", (now, prefix)
        ) as cur:
            return await cur.fetchone() is not None

    async def list_dead_api_key_prefixes(self, now: str) -> set[str]:
        """Every prefix whose API key was revoked, or expired by ``now``."""
        async with self._db.query(_DEAD_KEYS_SQL, (now,)) as cur:
            return {str(row[0]) for row in await cur.fetchall()}

    async def list_keyed_agent_names(self, now: str) -> dict[str, str]:
        """The display names of agents whose API key works at ``now``, by prefix."""
        async with self._db.query(
            "SELECT a.prefix, a.display_name FROM agents a JOIN api_keys k ON k.prefix = a.prefix "
            "WHERE k.revoked_at IS NULL AND (k.expires_at IS NULL OR k.expires_at > ?)",
            (now,),
        ) as cur:
            return {str(r[0]): str(r[1]) for r in await cur.fetchall()}

    async def get_agent_message_ends(self, message_id: str) -> tuple[str, str] | None:
        """The sender and recipient of a message, or None when there is no such message."""
        async with self._db.query(
            "SELECT from_prefix, to_prefix FROM agent_messages WHERE id = ?", (message_id,)
        ) as cur:
            row = await cur.fetchone()
        return (str(row[0]), str(row[1])) if row is not None else None

    async def count_unacked_messages(self, *, to_prefix: str, from_prefix: str) -> int:
        async with self._db.query(_PAIR_PENDING, (to_prefix, from_prefix)) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row is not None else 0

    @writes
    async def insert_agent_message(
        self,
        *,
        message_id: str,
        from_prefix: str,
        to_prefix: str,
        reply_to: str | None,
        body: str,
        created_at: str,
        max_unacked: int,
    ) -> bool:
        """Store a message unless the pair already has ``max_unacked`` pending.

        The cap is checked by the INSERT itself, so concurrent sends cannot all pass it.
        """
        db = self._db
        changed = await db.execute(
            "INSERT INTO agent_messages (id, from_prefix, to_prefix, reply_to, body, created_at) "
            f"SELECT ?, ?, ?, ?, ?, ? WHERE ({_PAIR_PENDING}) < ?",
            (
                message_id,
                from_prefix,
                to_prefix,
                reply_to,
                body,
                created_at,
                to_prefix,
                from_prefix,
                max_unacked,
            ),
        )
        inserted = changed == 1
        if inserted:
            # A persistent counter, never the surviving rows' MAX: retention must not let a
            # sequence come back below a stored read mark or cursor.
            await db.execute(_NEXT_SEQ)
            await db.execute(
                "INSERT INTO agent_message_order (message_id, seq) "
                "SELECT ?, last_seq FROM agent_message_seq WHERE id = 1",
                (message_id,),
            )
        return inserted

    @writes
    async def prune_agent_messages(
        self, *, now: str, read_before: str, unread_gone_before: str
    ) -> int:
        """Delete read or declined messages older than ``read_before``, and unread ones older than
        ``unread_gone_before`` whose recipient can never read them: its key is revoked or expired
        at ``now``, or it is a keyless MCP session not seen since then. Returns how many went."""
        db = self._db
        read = await db.execute(
            "DELETE FROM agent_messages WHERE created_at < ? "
            f"AND (acked_at IS NOT NULL OR id IN ({_DECLINED}))",
            (read_before,),
        )
        unread = await db.execute(
            "DELETE FROM agent_messages WHERE acked_at IS NULL AND created_at < ? AND ("
            f"to_prefix IN ({_DEAD_KEYS_SQL}) OR (to_prefix LIKE 'mcp-%' AND to_prefix NOT IN "
            "(SELECT prefix FROM agents WHERE last_seen_at >= ?)))",
            (unread_gone_before, now, unread_gone_before),
        )
        return read + unread

    async def list_inbox_messages(
        self,
        *,
        recipient_prefix: str,
        from_prefix: str | None,
        after_message_id: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        """Messages to ``recipient_prefix`` after a cursor, or every unread one without one."""
        sql = [
            f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages "
            "JOIN agent_message_order o ON o.message_id = agent_messages.id "
            f"WHERE to_prefix = ? AND {_DELIVERABLE}"
        ]
        params: list[object] = [recipient_prefix]
        if from_prefix is not None:
            sql.append("AND from_prefix = ?")
            params.append(from_prefix)
        if after_message_id is not None:
            # Insertion order (seq, taken under the write lock) holds across processes; a ULID
            # minted by another process in the same millisecond can sort below a cursor read.
            sql.append(
                "AND (o.seq > (SELECT seq FROM agent_message_order WHERE message_id = ?) "
                "OR (NOT EXISTS (SELECT 1 FROM agent_messages WHERE id = ?) AND id > ?))"
            )
            params.extend([after_message_id] * 3)
        else:
            sql.append("AND acked_at IS NULL")
        sql.append("ORDER BY o.seq ASC LIMIT ?")
        params.append(limit)
        async with self._db.query(" ".join(sql), params) as cur:
            return [dict(r) async for r in cur]

    @writes
    async def mark_agent_message_acked(
        self, message_id: str, *, to_prefix: str, at: str
    ) -> dict[str, Any] | None:
        """Ack a message addressed to ``to_prefix`` (kept as it was if already acked)."""
        db = self._db
        async with db.query(
            f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages "
            f"WHERE id = ? AND to_prefix = ? AND {_DELIVERABLE}",
            (message_id, to_prefix),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        found = dict(row)
        if found["acked_at"] is None:
            found["acked_at"] = at
            await db.execute(
                "UPDATE agent_messages SET acked_at = ? WHERE id = ?", (at, message_id)
            )
        return found

    @writes
    async def mark_agent_messages_acked(
        self, message_ids: list[str], *, to_prefix: str, at: str
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Ack every listed message to ``to_prefix``, or none: returns (rows, ids not found)."""
        db = self._db
        marks = ", ".join("?" for _ in message_ids)
        async with db.query(
            f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages "
            f"WHERE id IN ({marks}) AND to_prefix = ? AND {_DELIVERABLE}",
            (*message_ids, to_prefix),
        ) as cur:
            found = {str(r["id"]): dict(r) async for r in cur}
        missing = [m for m in message_ids if m not in found]
        if missing:
            return [], missing
        await db.execute(
            f"UPDATE agent_messages SET acked_at = ? WHERE id IN ({marks}) AND acked_at IS NULL",
            (at, *message_ids),
        )
        rows = [found[m] for m in dict.fromkeys(message_ids)]
        for row in rows:
            row["acked_at"] = row["acked_at"] or at
        return rows, []

    async def get_agent_message_lease(self, message_id: str) -> tuple[str | None, bool]:
        """The lease a message is held under (None when none holds it) and whether it was ever
        handed to its recipient (delivered or acked)."""
        async with self._db.query(
            "SELECT l.lease_id, m.acked_at IS NOT NULL OR d.message_id IS NOT NULL "
            "FROM agent_messages m "
            "LEFT JOIN agent_message_leases l ON l.message_id = m.id "
            "LEFT JOIN agent_message_deliveries d ON d.message_id = m.id WHERE m.id = ?",
            (message_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None, False
        return (str(row[0]) if row[0] is not None else None), bool(row[1])

    @writes
    async def mark_inbox_drained(
        self,
        prefix: str,
        *,
        now: str,
        lease_until: str,
        limit: int,
        lease_id: str,
        ack: str | None = None,
        ack_through: tuple[str, str] | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Ack the batch the caller names, then lease and return the oldest ``limit`` unread
        messages to ``prefix`` that no live lease holds under ``lease_id``; also whether more wait.

        ``ack`` acks every message leased under that token. ``ack_through`` (lease, message id)
        acks that lease's messages up to the id and releases its later ones, to be handed out
        again now. Nothing else is acked: a lease that runs out is released, so a batch nobody
        acked comes back.
        """
        db = self._db
        acks: list[tuple[str, tuple[str, ...]]] = []
        if ack is not None:
            acks.append(("lease_id = ?", (ack,)))
        if ack_through is not None:
            acks.append(
                (
                    "lease_id = ? AND message_id IN (SELECT message_id FROM agent_message_order "
                    f"WHERE seq <= {_SEQ_OF})",
                    ack_through,
                )
            )
        for where, params in acks:
            await db.execute(
                "UPDATE agent_messages SET acked_at = ? WHERE to_prefix = ? AND acked_at IS NULL "
                f"AND id IN (SELECT message_id FROM agent_message_leases WHERE {where})",
                (now, prefix, *params),
            )
        mine = "message_id IN (SELECT id FROM agent_messages WHERE to_prefix = ?)"
        await db.execute(
            f"DELETE FROM agent_message_leases WHERE {mine} AND (leased_until <= ? OR "
            "message_id IN (SELECT id FROM agent_messages WHERE acked_at IS NOT NULL) "
            "OR lease_id = ?)",
            (prefix, now, ack_through[0] if ack_through is not None else ""),
        )
        free = (
            "to_prefix = ? AND acked_at IS NULL "
            f"AND {_DELIVERABLE} AND id NOT IN (SELECT message_id FROM agent_message_leases)"
        )
        async with self._db.query(
            f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages "
            "JOIN agent_message_order o ON o.message_id = agent_messages.id "
            f"WHERE {free} ORDER BY o.seq ASC LIMIT ?",
            (prefix, limit + 1),
        ) as cur:
            rows = [dict(r) async for r in cur]
        more = len(rows) > limit
        rows = rows[:limit]
        await db.executemany(
            "INSERT INTO agent_message_leases (message_id, lease_id, leased_until) "
            "VALUES (?, ?, ?)",
            [(str(r["id"]), lease_id, lease_until) for r in rows],
        )
        await self.mark_agent_messages_delivered([str(r["id"]) for r in rows], at=now)
        return rows, more

    @writes
    async def mark_agent_messages_delivered(self, message_ids: list[str], *, at: str) -> None:
        """Note that the recipient received these messages; the first time is kept."""
        await self._db.executemany(
            "INSERT INTO agent_message_deliveries (message_id, delivered_at) VALUES (?, ?) "
            "ON CONFLICT (message_id) DO NOTHING",
            [(m, at) for m in message_ids],
        )

    async def count_unread_agent_messages(self) -> dict[str, int]:
        """Unread, deliverable messages per recipient (held and declined ones left out)."""
        async with self._db.query(
            "SELECT to_prefix, COUNT(*) AS n FROM agent_messages "
            f"WHERE acked_at IS NULL AND {_DELIVERABLE} GROUP BY to_prefix"
        ) as cur:
            return {str(r["to_prefix"]): int(r["n"]) async for r in cur}

    async def has_unacked_messages(self, prefix: str) -> bool:
        async with self._db.query(
            "SELECT 1 FROM agent_messages WHERE to_prefix = ? AND acked_at IS NULL "
            f"AND {_DELIVERABLE} LIMIT 1",
            (prefix,),
        ) as cur:
            return await cur.fetchone() is not None

    async def list_live_agents(self, *, now: str, seen_since: str) -> list[dict[str, Any]]:
        """Agents whose key still works (at ``now``) seen since ``seen_since``, latest first."""
        async with self._db.query(
            f"SELECT {_AGENT_COLUMNS} FROM agents "
            f"WHERE prefix NOT IN ({_DEAD_KEYS_SQL}) AND last_seen_at >= ? "
            "ORDER BY last_seen_at DESC",
            (now, seen_since),
        ) as cur:
            return [dict(r) async for r in cur]

    async def list_thread_messages(
        self, prefix: str, with_prefix: str, *, before_message_id: str | None, limit: int
    ) -> list[dict[str, Any]]:
        """Both directions of one pair's thread, newest written first."""
        sql = (
            f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages {_ORDERED} "
            "WHERE ((from_prefix = ? AND to_prefix = ?) OR (from_prefix = ? AND to_prefix = ?)) "
            f"AND {_DELIVERABLE}"
        )
        params: list[object] = [prefix, with_prefix, with_prefix, prefix]
        if before_message_id is not None:
            sql += f" AND {_BEFORE}"
            params.extend([before_message_id] * 3)
        params.append(limit)
        async with self._db.query(sql + " ORDER BY o.seq DESC LIMIT ?", params) as cur:
            return [dict(r) async for r in cur]

    async def list_recent_messages(
        self, *, before_message_id: str | None, limit: int
    ) -> list[dict[str, Any]]:
        """The newest messages across every pair, newest written first."""
        sql = f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages {_ORDERED} WHERE {_DELIVERABLE}"
        params: list[object] = []
        if before_message_id is not None:
            sql += f" AND {_BEFORE}"
            params.extend([before_message_id] * 3)
        params.append(limit)
        async with self._db.query(sql + " ORDER BY o.seq DESC LIMIT ?", params) as cur:
            return [dict(r) async for r in cur]
