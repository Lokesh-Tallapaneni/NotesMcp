"""Automations that ask an agent: their runs and conversations, as ``cache.automation_agents``.

A run is one matching event for one agent. It waits for the person (``waiting``) or for its turn
(``queued``), is ``working`` once its prompt is posted in a conversation, and ends ``done``,
``skipped`` or ``failed``. Every step is one statement that names the state it leaves, so two
passes never start or answer a run twice. The rules live in ``services.automation_agent_runs``.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final

from notesmcp.cache._automation_agent_steps import ENDED as _ENDED
from notesmcp.cache._automation_agent_steps import UNSTARTED, erase_ended
from notesmcp.cache._automation_rows import NewAgentRun, RunWindow, StoredAgentRun
from notesmcp.cache._automation_rows import agent_run_row as _run
from notesmcp.cache._host import CacheRepository
from notesmcp.cache._protocols import writes
from notesmcp.cache._record_events import LINKED_RECORD

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

# Ended runs are kept this long, up to this many per automation.
_ENDED_KEPT: Final = timedelta(days=90)
_ENDED_KEPT_MAX: Final[int] = 500
# A run's agent may ask another agent, whose changes are the run's too: a turn that ended this
# long before what is looked at is not followed further.
_CHAIN: Final = timedelta(days=1)


class AutomationAgentStore(CacheRepository):
    """Every query over agent runs; reached as ``cache.automation_agents``."""

    def __init__(self, *, database: Database) -> None:
        super().__init__(database=database)

    @writes
    async def add_agent_runs(self, runs: Sequence[NewAgentRun], *, at: datetime) -> None:
        await self._db.executemany(
            "INSERT INTO automation_agent_runs (id, automation_id, agent_id, agent_name, "
            "agent_prefix, event, item_id, record_id, title, prompt, about, status, reason, "
            "queued_at, ended_at) VALUES (?, ?, ?, ?, ?, ?, ?, "
            f"CASE WHEN ? = '' THEN NULL ELSE {LINKED_RECORD} END, ?, ?, ?, ?, ?, ?, ?)",
            [(r.id, r.automation_id, r.agent_id, r.agent_name, r.agent_prefix, r.event, r.item_id,
              r.record_id or "", r.record_id or "", r.record_id or "", r.record_id or "",
              r.title, r.prompt, r.about, r.status, r.reason, at.isoformat(),
              at.isoformat() if r.status == "failed" else None) for r in runs],
        )  # fmt: skip

    async def get_agent_run(self, run_id: str) -> StoredAgentRun | None:
        async with self._db.query(
            "SELECT * FROM automation_agent_runs WHERE id = ?", (run_id,)
        ) as cur:
            return _run(row) if (row := await cur.fetchone()) is not None else None

    async def list_open_agent_runs(self, status: str, *, limit: int) -> list[StoredAgentRun]:
        """The ``waiting``, ``queued`` or ``working`` runs, oldest first."""
        async with self._db.query(
            "SELECT * FROM automation_agent_runs WHERE status = ? ORDER BY id LIMIT ?",
            (status, limit),
        ) as cur:
            return [_run(r) async for r in cur]

    async def list_queued_agent_runs(self, *, per_automation: int) -> list[StoredAgentRun]:
        """The queued runs, oldest first, at most ``per_automation`` of each automation, so one
        that queued many never hides the others."""
        async with self._db.query(
            "SELECT * FROM (SELECT r.*, ROW_NUMBER() OVER (PARTITION BY automation_id ORDER BY id) "
            "AS n FROM automation_agent_runs r WHERE status = 'queued') AS ranked "
            "WHERE n <= ? ORDER BY id",
            (per_automation,),
        ) as cur:
            return [_run(r) async for r in cur]

    async def count_unstarted(self, automation_id: str) -> int:
        row = await self._db.fetch_one(
            f"SELECT COUNT(*) FROM automation_agent_runs WHERE automation_id = ? AND {UNSTARTED}",
            (automation_id,),
        )
        return int(row[0]) if row else 0

    async def count_waiting_runs(self) -> int:
        """Runs that wait for the person's Run or Skip, across automations."""
        row = await self._db.fetch_one(
            "SELECT COUNT(*) FROM automation_agent_runs WHERE status = 'waiting'"
        )
        return int(row[0]) if row else 0

    async def has_open_agent_runs(self) -> bool:
        row = await self._db.fetch_one(
            "SELECT 1 FROM automation_agent_runs "
            "WHERE status IN ('waiting', 'queued', 'working') LIMIT 1"
        )
        return row is not None

    async def count_runs_by_automation(self, since: datetime) -> dict[str, tuple[int, int, int]]:
        """Per automation: runs that wait for the person, those started since ``since``, and all
        that are kept."""
        async with self._db.query(
            "SELECT automation_id, SUM(CASE WHEN status = 'waiting' THEN 1 ELSE 0 END) AS waits, "
            "SUM(CASE WHEN started_at >= ? THEN 1 ELSE 0 END) AS ran, COUNT(*) AS kept "
            "FROM automation_agent_runs GROUP BY automation_id",
            (since.isoformat(),),
        ) as cur:
            return {
                str(r["automation_id"]): (int(r["waits"]), int(r["ran"]), int(r["kept"]))
                async for r in cur
            }

    async def count_started_since(self, automation_id: str, since: datetime) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) FROM automation_run_prompts WHERE automation_id = ? AND sent_at >= ?",
            (automation_id, since.isoformat()),
        )
        return int(row[0]) if row else 0

    async def list_recent_agent_runs(
        self, *, per_automation: int, automation_id: str | None = None
    ) -> list[StoredAgentRun]:
        """Each automation's open runs and its newest ended ones (or one automation's), newest
        first."""
        async with self._db.query(
            "SELECT * FROM (SELECT r.*, ROW_NUMBER() OVER (PARTITION BY automation_id "
            f"ORDER BY CASE WHEN {_ENDED} THEN 1 ELSE 0 END, id DESC) AS n "
            "FROM automation_agent_runs r WHERE automation_id = COALESCE(?, automation_id)) "
            "AS ranked WHERE n <= ? OR status IN ('waiting', 'queued', 'working') "
            "ORDER BY id DESC",
            (automation_id, per_automation),
        ) as cur:
            return [_run(r) async for r in cur]

    async def list_agent_runs_since(
        self, automation_id: str, since: datetime
    ) -> list[StoredAgentRun]:
        """One automation's runs started, skipped or failed since ``since``, oldest first."""
        async with self._db.query(
            "SELECT * FROM automation_agent_runs WHERE automation_id = ? "
            "AND COALESCE(started_at, ended_at) >= ? ORDER BY id",
            (automation_id, since.isoformat()),
        ) as cur:
            return [_run(r) async for r in cur]

    async def get_runs_of_messages(self, message_ids: Collection[str]) -> dict[str, StoredAgentRun]:
        """The run whose prompt each of these messages is, for those that are one."""
        if not message_ids:
            return {}
        marks = ", ".join("?" for _ in message_ids)
        async with self._db.query(
            f"SELECT * FROM automation_agent_runs WHERE message_id IN ({marks})",
            list(message_ids),
        ) as cur:
            return {str(r["message_id"]): _run(r) async for r in cur}

    async def list_run_windows(self, since: str) -> list[RunWindow]:
        """When agents worked on runs, for work not over by ``since``, with the names each key is
        logged under: the turns that read a run's prompt, and what another agent did with a
        message sent to it during such work. An agent run outside this server has no turns: its
        work lasts from the message to its answer, or a day without one."""
        chain = (datetime.fromisoformat(since) - _CHAIN).isoformat()
        async with self._db.query(
            "WITH RECURSIVE in_runs (prefix, started_at, ended_at) AS ("
            "SELECT a.key_prefix, t.started_at, t.ended_at FROM automation_run_prompts p "
            "JOIN agent_turn_messages l ON l.message_id = p.message_id "
            "JOIN agent_turns t ON t.id = l.turn_id "
            "JOIN managed_agents a ON a.id = t.agent_id "
            "WHERE t.ended_at IS NULL OR t.ended_at >= ? "
            "UNION SELECT m.to_prefix, COALESCE(t.started_at, m.created_at), "
            "CASE WHEN t.id IS NOT NULL THEN t.ended_at ELSE (SELECT MAX(r.created_at) "
            "FROM agent_messages r WHERE r.from_prefix = m.to_prefix "
            "AND r.created_at >= m.created_at AND r.reply_to = m.id) END "
            "FROM in_runs s JOIN agent_messages m ON m.from_prefix = s.prefix "
            "AND m.created_at >= s.started_at "
            "AND (s.ended_at IS NULL OR m.created_at <= s.ended_at) "
            "LEFT JOIN managed_agents a ON a.key_prefix = m.to_prefix "
            "LEFT JOIN agent_turn_messages l ON l.message_id = m.id "
            "LEFT JOIN agent_turns t ON t.id = l.turn_id "
            "WHERE t.id IS NOT NULL OR (a.id IS NULL AND m.created_at >= ? "
            # The person's key is no agent, and a message that waits for approval was not sent.
            "AND EXISTS (SELECT 1 FROM api_keys k WHERE k.prefix = m.to_prefix "
            "AND k.kind = 'agent') AND NOT EXISTS (SELECT 1 FROM agent_message_chat c "
            "WHERE c.message_id = m.id AND c.held IS NOT NULL))) "
            "SELECT w.prefix, k.label, w.started_at, w.ended_at FROM in_runs w "
            "LEFT JOIN api_keys k ON k.prefix = w.prefix "
            "WHERE w.ended_at IS NULL OR w.ended_at >= ?",
            (chain, chain, since),
        ) as cur:
            return [
                RunWindow(
                    prefix=str(r["prefix"]),
                    label=r["label"],
                    started_at=str(r["started_at"]),
                    ended_at=r["ended_at"],
                )
                async for r in cur
            ]

    async def count_changes_in_runs(self, run_ids: Collection[str]) -> dict[str, dict[str, int]]:
        """Per run, how many changes its agent logged while it worked on it, by op. An agent that
        worked in another conversation at the same moment has those counted too."""
        if not run_ids:
            return {}
        marks = ", ".join("?" for _ in run_ids)
        found: dict[str, dict[str, int]] = {}
        async with self._db.query(
            "SELECT r.id AS run, c.op AS op, COUNT(DISTINCT c.id) AS n "
            "FROM automation_agent_runs r "
            "LEFT JOIN agent_turn_messages l ON l.message_id = r.message_id "
            "LEFT JOIN agent_turns t ON t.id = l.turn_id "
            "JOIN item_changes c ON c.actor_prefix = r.agent_prefix AND c.by_agent = 1 "
            "AND c.at >= COALESCE(t.started_at, r.started_at) "
            "AND (COALESCE(t.ended_at, r.ended_at) IS NULL "
            "OR c.at <= COALESCE(t.ended_at, r.ended_at)) "
            f"WHERE r.id IN ({marks}) AND c.op NOT LIKE 'refused:%' GROUP BY r.id, c.op",
            list(run_ids),
        ) as cur:
            async for row in cur:
                found.setdefault(str(row["run"]), {})[str(row["op"])] = int(row["n"])
        return found

    @writes
    async def approve_agent_run(self, run_id: str) -> bool:
        """The person's Run: it takes its turn now. False when it no longer waits for them."""
        return await self._db.execute(
            "UPDATE automation_agent_runs SET status = 'queued', by_person = 1 "
            "WHERE id = ? AND status = 'waiting'",
            (run_id,),
        ) > 0  # fmt: skip

    @writes
    async def hold_agent_run(self, run_id: str, reason: str | None) -> bool:
        """Say what a queued run waits for; False when it already says so."""
        return await self._db.execute(
            "UPDATE automation_agent_runs SET reason = ? WHERE id = ? AND status = 'queued' "
            "AND COALESCE(reason, '') <> COALESCE(?, '')",
            (reason, run_id, reason),
        ) > 0  # fmt: skip

    @writes
    async def begin_agent_run(self, run_id: str, *, at: datetime) -> bool:
        """Take a queued run to start it; False when another pass (or a Skip) got there first."""
        return await self._db.execute(
            "UPDATE automation_agent_runs SET status = 'working', reason = NULL, started_at = ? "
            "WHERE id = ? AND status = 'queued'",
            (at.isoformat(), run_id),
        ) > 0  # fmt: skip

    @writes
    async def set_agent_run_message(self, run_id: str, *, chat_id: str, message_id: str) -> None:
        """Name the conversation and the message a started run's prompt went out in."""
        await self._db.execute(
            "UPDATE automation_agent_runs SET chat_id = ?, message_id = ? WHERE id = ?",
            (chat_id, message_id, run_id),
        )
        await self._db.execute(
            "INSERT INTO automation_run_prompts (message_id, automation_id, sent_at) "
            "SELECT message_id, automation_id, started_at FROM automation_agent_runs WHERE id = ?",
            (run_id,),
        )

    @writes
    async def end_agent_run(
        self, run_id: str, status: str, *, was: Collection[str], reason: str | None, at: str
    ) -> bool:
        """End a run that is still in one of ``was``."""
        marks = ", ".join("?" for _ in was)
        ended = await self._db.execute(
            "UPDATE automation_agent_runs SET status = ?, reason = ?, ended_at = ? "
            f"WHERE id = ? AND status IN ({marks})",
            (status, reason, at, run_id, *was),
        )
        if ended:
            await erase_ended(self._db)
        return ended > 0

    @writes
    async def expire_agent_runs(self, before: datetime, *, reason: str, at: datetime) -> int:
        """Skip what waited for the person since before ``before``; answers how many."""
        expired = await self._db.execute(
            "UPDATE automation_agent_runs SET status = 'skipped', reason = ?, ended_at = ? "
            "WHERE status = 'waiting' AND queued_at < ?",
            (reason, at.isoformat(), before.isoformat()),
        )
        if expired:
            await erase_ended(self._db)
        return expired

    @writes
    async def disable_automations_of_agent(self, agent_id: str, reason: str, *, at: str) -> int:
        """Turn off every automation that asks a deleted agent and skip what waited for it."""
        db = self._db
        await db.execute(
            "UPDATE automation_agent_runs SET status = 'skipped', reason = ?, ended_at = ? "
            "WHERE agent_id = ? AND status IN ('waiting', 'queued')",
            (reason, at, agent_id),
        )
        await erase_ended(db)
        return await db.execute(
            "UPDATE automations SET enabled = 0, disabled_reason = ?, updated_at = ? "
            "WHERE id IN (SELECT automation_id FROM automation_agents WHERE agent_id = ?)",
            (reason, at, agent_id),
        )

    # Conversations --------------------------------------------------------------------------

    async def get_ongoing_chat(self, automation_id: str, agent_prefix: str) -> str | None:
        """The newest open conversation this automation has with the agent."""
        row = await self._db.fetch_one(
            "SELECT c.id FROM automation_chats a JOIN agent_chats c ON c.id = a.chat_id "
            "JOIN agent_chat_members m ON m.chat_id = c.id AND m.prefix = ? "
            "WHERE a.automation_id = ? AND c.archived_at IS NULL "
            "ORDER BY c.created_at DESC, c.id DESC LIMIT 1",
            (agent_prefix, automation_id),
        )
        return str(row[0]) if row else None

    @writes
    async def add_automation_chat(self, chat_id: str, automation_id: str) -> None:
        await self._db.execute(
            "INSERT INTO automation_chats (chat_id, automation_id) VALUES (?, ?) "
            "ON CONFLICT (chat_id) DO NOTHING",
            (chat_id, automation_id),
        )

    async def get_automations_of_chats(
        self, chat_ids: Collection[str]
    ) -> dict[str, tuple[str, str]]:
        """``(id, name)`` of the automation behind each of these conversations that has one."""
        if not chat_ids:
            return {}
        marks = ", ".join("?" for _ in chat_ids)
        async with self._db.query(
            "SELECT c.chat_id, a.id, a.name FROM automation_chats c "
            f"JOIN automations a ON a.id = c.automation_id WHERE c.chat_id IN ({marks})",
            list(chat_ids),
        ) as cur:
            return {str(r["chat_id"]): (str(r["id"]), str(r["name"])) async for r in cur}

    @writes
    async def prune_agent_runs(self, now: datetime) -> None:
        """Drop runs that ended 90 days ago and those past the newest 500 of an automation. A
        conversation left with no run is archived, under its agent."""
        db = self._db
        await db.execute(
            f"DELETE FROM automation_agent_runs WHERE {_ENDED} AND (ended_at < ? OR id IN ("
            "SELECT id FROM (SELECT id, ROW_NUMBER() OVER "
            "(PARTITION BY automation_id ORDER BY id DESC) AS n FROM automation_agent_runs "
            f"WHERE {_ENDED}) AS kept WHERE n > ?))",
            ((now - _ENDED_KEPT).isoformat(), _ENDED_KEPT_MAX),
        )
        await db.execute(
            "DELETE FROM automation_run_prompts WHERE sent_at < ?",
            ((now - _ENDED_KEPT).isoformat(),),
        )
        gone = (
            "SELECT c.chat_id FROM automation_chats c WHERE NOT EXISTS "
            "(SELECT 1 FROM automation_agent_runs r WHERE r.chat_id = c.chat_id)"
        )
        await db.execute(
            f"UPDATE agent_chats SET archived_at = ? WHERE archived_at IS NULL AND id IN ({gone})",
            (now.isoformat(),),
        )
        await db.execute(f"DELETE FROM automation_chats WHERE chat_id IN ({gone})")


__all__ = ["AutomationAgentStore", "NewAgentRun", "RunWindow", "StoredAgentRun"]
