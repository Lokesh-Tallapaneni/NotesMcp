"""Keeps every enabled managed agent running in the ``--web`` server, one worker task each.

Only one server process may run agents on a database: the supervisor records its process id in
``app_settings`` and refuses to start agents while another live process holds that row.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from notesmcp.agent_sessions.managed import (
    DEFAULT_PAIR_LIMIT,
    INTERRUPTED,
    RESTARTED_MID_TURN,
    STOPPED_BY_YOU,
    STOPPED_MID_TURN,
    AgentHost,
    ManagedAgent,
    RuntimeFactory,
)
from notesmcp.agent_sessions.process import pid_alive
from notesmcp.agent_sessions.progress import ProgressView
from notesmcp.agent_sessions.runtimes import RUNTIMES
from notesmcp.core.errors import ConfigError, NotFoundError

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.aggregator.service import AggregatorService

logger = logging.getLogger(__name__)

CLAIM_KEY: Final = "agent_supervisor"


class Supervisor:
    """Starts, stops and restarts managed agents; see ``ManagedAgent`` for what each one does."""

    def __init__(
        self,
        agg: AggregatorService,
        *,
        wake: WakeRegistry,
        mcp_url: str,
        state_root: Path,
        runtimes: Mapping[str, RuntimeFactory] = RUNTIMES,
        pair_limit: int = DEFAULT_PAIR_LIMIT,
    ) -> None:
        self._agg = agg
        self._host = AgentHost(
            cache=agg.cache,
            wake=wake,
            credentials=agg.credential_store,
            publish=agg.publish_event,
            runtimes=runtimes,
            mcp_url=mcp_url,
            state_root=state_root,
            pair_limit=pair_limit,
            local_day=agg.local_day,
        )
        self._workers: dict[str, tuple[ManagedAgent, asyncio.Task[None]]] = {}
        self._lock = asyncio.Lock()
        self._claimed = False

    @property
    def pair_limit(self) -> int:
        """Replies in a row between two agents before their thread pauses."""
        return self._host.pair_limit

    async def start(self) -> None:
        """Start every enabled agent, unless another server process already runs them."""
        if not await self._claim():
            return
        for row in await self._host.cache.list_managed_agents():
            if row.enabled:
                await self._launch(row.id)
            elif row.state not in ("stopped", "failed"):
                # Left over from a server that did not stop cleanly.
                await self._host.cache.update_managed_agent(row.id, state="stopped")

    async def stop(self) -> None:
        """Stop every agent (they start again with the server) and give up the claim."""
        for agent_id in list(self._workers):
            await self._halt(agent_id, INTERRUPTED)
        if self._claimed:
            await self._host.cache.delete_app_setting(CLAIM_KEY)
            self._claimed = False

    def state_of(self, agent_id: str) -> str:
        worker = self._workers.get(agent_id)
        return worker[0].state if worker is not None else "stopped"

    def current_progress(self, agent_id: str) -> ProgressView | None:
        """What the agent's running turn has shown so far, or None when it is not in a turn."""
        worker = self._workers.get(agent_id)
        return worker[0].current_progress() if worker is not None else None

    def attach_command(self, agent_id: str) -> str | None:
        """The command that opens this agent's session in a terminal, when its runtime has one."""
        worker = self._workers.get(agent_id)
        runtime = worker[0].runtime if worker is not None else None
        command = getattr(runtime, "attach_command", None)
        return command if isinstance(command, str) else None

    def forget_state_folder(self, agent_id: str) -> None:
        """Remove a deleted agent's folder (its MCP config holds the now revoked key)."""
        folder = self._host.state_root / agent_id
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            return
        except OSError as e:
            logger.warning(
                "agent_state_folder_kept", extra={"folder": str(folder), "error": str(e)}
            )

    async def start_agent(self, agent_id: str) -> None:
        await self._require(agent_id)
        await self._host.cache.update_managed_agent(agent_id, enabled=True)
        if agent_id in self._workers and not self._workers[agent_id][1].done():
            return
        await self._launch(agent_id)

    async def stop_agent(self, agent_id: str) -> None:
        await self._require(agent_id)
        await self._host.cache.update_managed_agent(agent_id, enabled=False)
        await self._halt(agent_id, STOPPED_MID_TURN)

    async def restart_agent(self, agent_id: str) -> None:
        await self._require(agent_id)
        await self._halt(agent_id, RESTARTED_MID_TURN)
        await self._host.cache.update_managed_agent(agent_id, enabled=True)
        await self._launch(agent_id)

    async def stop_answer(self, agent_id: str) -> None:
        """End the answer the agent is writing for good: its messages fail, it takes the next."""
        await self._require(agent_id)
        await self._halt(agent_id, STOPPED_BY_YOU, settle=True)
        await self._host.cache.update_managed_agent(agent_id, enabled=True)
        await self._launch(agent_id)

    async def resume_chat(self, chat_id: str) -> None:
        """Let a chat paused by the reply limit run again, its reply count back at zero."""
        cache = self._host.cache
        await cache.update_chat(chat_id, reply_count=0, paused_at=None)
        for member in await cache.list_chat_members(chat_id):
            self._host.wake.wake(member.prefix)
        await self._host.publish({"type": "agent_chat", "chat": chat_id, "change": "status"})

    async def _require(self, agent_id: str) -> None:
        if await self._host.cache.get_managed_agent(agent_id) is None:
            raise NotFoundError(f"managed agent not found: {agent_id}")

    async def _launch(self, agent_id: str) -> None:
        if not self._claimed:
            raise ConfigError("agents run in another NotesMCP server on this database")
        async with self._lock:
            row = await self._host.cache.get_managed_agent(agent_id)
            if row is None:
                return
            worker = ManagedAgent(self._host, row)
            task = asyncio.create_task(worker.run(), name=f"agent:{row.name}")
            self._workers[agent_id] = (worker, task)

    async def _halt(self, agent_id: str, reason: str, *, settle: bool = False) -> None:
        async with self._lock:
            entry = self._workers.pop(agent_id, None)
        if entry is None:
            return
        worker, task = entry
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await worker.shutdown()
        await worker.close_working_turns(reason, settle=settle)
        await self._host.cache.update_managed_agent(agent_id, state="stopped")
        await self._host.publish({"type": "agent_session", "id": agent_id, "state": "stopped"})

    async def _claim(self) -> bool:
        """Record this process as the one running agents; False if another live one is."""
        cache = self._host.cache
        stored = await cache.get_app_setting(CLAIM_KEY)
        if stored:
            try:
                pid = int(json.loads(stored)["pid"])
            except (ValueError, KeyError, TypeError):
                pid = None
            if pid is not None and pid != os.getpid() and pid_alive(pid):
                refusal = ConfigError(
                    f"agents are already run by another NotesMCP server (process {pid}) on "
                    "this database; managed agents will not start in this one"
                )
                logger.error(str(refusal), extra={"other_pid": pid})
                return False
        claim = {"pid": os.getpid(), "since": datetime.now(UTC).isoformat()}
        await cache.set_app_setting(CLAIM_KEY, json.dumps(claim))
        self._claimed = True
        return True


__all__ = ["CLAIM_KEY", "Supervisor"]
