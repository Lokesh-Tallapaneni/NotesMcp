"""Keeps every enabled managed agent running in the ``--web`` server, one worker task each.

Only one server process may run agents on a database: the supervisor records a claim in
``app_settings`` (process id and a token; the row's ``updated_at`` is the lease it renews) and
refuses to start agents while another live process holds an unlapsed claim. Every durable write
of a turn is fenced: it runs in a write block that first renews the claim, and stops the agents
instead of writing once another server holds it. A server that cannot renew stops its agents
before its lease runs out, so a successor never runs beside it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shutil
import socket
import time
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.managed import (
    DEFAULT_PAIR_LIMIT,
    INTERRUPTED,
    RESTARTED_MID_TURN,
    STOPPED_BY_YOU,
    STOPPED_MID_TURN,
    AgentHost,
    ClaimLostError,
    ManagedAgent,
)
from notesmcp.agent_sessions.process import pid_alive, reap_recorded
from notesmcp.agent_sessions.progress import ProgressView
from notesmcp.agent_sessions.runtime import ModelChoice, Runtime, RuntimeFactory
from notesmcp.agent_sessions.usage import Reading, UsageSampler, usage_payload
from notesmcp.core.errors import ConfigError, DatabaseBusyError, NotFoundError
from notesmcp.core.ulid import new_ulid

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.aggregator.service import AggregatorService

logger = logging.getLogger(__name__)

# How often the running conversations' CPU and memory are read.
USAGE_EVERY_S: Final = 2.0

CLAIM_KEY: Final = "agent_supervisor"
# The running server renews its claim this often; one not renewed for CLAIM_LEASE has lapsed.
CLAIM_RENEW_S: Final = 30.0
CLAIM_LEASE: Final = timedelta(seconds=90)
# The machine a claim was made on: a process id means something only there.
_HOST: Final = socket.gethostname()
# How long Stop this answer waits for an interrupted turn to end before stopping the session.
SOFT_STOP_S: Final = 10.0


@dataclass(frozen=True, slots=True)
class _Claim:
    pid: int
    token: str | None
    # None in a claim written before leases: it lasts while its process lives.
    until: datetime | None
    # None in a claim written before hosts were recorded: taken as this machine's.
    host: str | None = None

    def holds(self, now: datetime) -> bool:
        """Whether another server still runs agents under this claim."""
        if self.host is not None and self.host != _HOST:
            # Another machine (a host starting the new instance beside the old one): its process
            # ids mean nothing here, so only its lease says whether it still runs agents.
            return self.until is not None and self.until > now
        live_lease = self.until is None or self.until > now
        return self.pid != os.getpid() and live_lease and pid_alive(self.pid)


def _read_claim(row: tuple[str, str] | None) -> _Claim | None:
    """The claim in a (value, updated_at) row; a lease runs from when the row was last written,
    or to the ``until`` that servers before fencing stored in the value."""
    if not row:
        return None
    stored, written = row
    try:
        raw = json.loads(stored)
        token = raw.get("token")
        until = raw.get("until")
        if until:
            ends: datetime | None = datetime.fromisoformat(until)
        elif token:
            ends = datetime.fromisoformat(written) + CLAIM_LEASE
        else:
            ends = None
        host = raw.get("host")
        return _Claim(
            pid=int(raw["pid"]),
            token=token,
            until=ends,
            host=str(host) if host is not None else None,
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class Supervisor:
    """Starts, stops and restarts managed agents; see ``ManagedAgent`` for what each one does."""

    def __init__(
        self,
        agg: AggregatorService,
        *,
        wake: WakeRegistry,
        mcp_url: str,
        state_root: Path,
        database: str = "",
        runtimes: Mapping[str, RuntimeFactory] | None = None,
        pair_limit: int = DEFAULT_PAIR_LIMIT,
    ) -> None:
        self._agg = agg
        self._host = AgentHost(
            cache=agg.cache,
            wake=wake,
            credentials=agg.credential_store,
            publish=agg.publish_event,
            runtimes=runtime_registry.factories() if runtimes is None else runtimes,
            mcp_url=mcp_url,
            state_root=state_root,
            database=database,
            pair_limit=pair_limit,
            local_day=agg.local_day,
            keep_claim=self.keep_claim,
        )
        self._workers: dict[str, tuple[ManagedAgent, asyncio.Task[None]]] = {}
        self._lock = asyncio.Lock()
        self._claimed = False
        self._token = new_ulid()
        # The claim row's value while this server holds it; it never changes, so a write block
        # rolled back after a fence leaves nothing out of date.
        self._claim_value: str | None = None
        # Workers stopped because the claim could not be renewed; they start again on renewal.
        self._paused = False
        self._renewer: asyncio.Task[None] | None = None
        # Ending sessions taken out of the map (a lost or unrenewable claim); stop() awaits them.
        self._cleanups: set[asyncio.Task[None]] = set()
        self._sampler = UsageSampler()
        self._usage: dict[str, dict[str, Reading]] = {}
        self._usage_task: asyncio.Task[None] | None = None
        self._beside: list[asyncio.Task[None]] = []

    @property
    def pair_limit(self) -> int:
        """Replies in a row between two agents before their thread pauses."""
        return self._host.pair_limit

    async def start(self) -> None:
        """Start every enabled agent, unless another server process already runs them.

        Either way the claim is then kept, or taken as soon as the other server lets it lapse.
        """
        if await self._claim():
            await self._begin_running()
        self._renewer = asyncio.create_task(self._renew(), name="agent-claim")
        self._usage_task = asyncio.create_task(self._sample_usage(), name="agent-usage")

    async def _begin_running(self) -> None:
        # Agents a server left running when it died hard (Codex keeps listening without it).
        reaped = await asyncio.to_thread(reap_recorded, self._host.state_root)
        if reaped:
            logger.warning("agent_processes_reaped", extra={"count": reaped})
        self._paused = False
        await self._launch_enabled()

    async def _launch_enabled(self) -> None:
        for row in await self._host.cache.agents.list_managed_agents():
            if row.enabled:
                await self._launch(row.id)
            elif row.state not in ("stopped", "failed"):
                # Left over from a server that did not stop cleanly.
                await self._host.cache.agents.update_managed_agent(row.id, state="stopped")

    async def stop(self) -> None:
        """Stop every agent (they start again with the server) and give up the claim."""
        sampling, self._usage_task = self._usage_task, None
        if sampling is not None:
            sampling.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sampling
        while self._beside:
            beside = self._beside.pop()
            beside.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await beside
        renewer, self._renewer = self._renewer, None
        if renewer is not None:
            renewer.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await renewer
        if self._database_is_ours():
            await self._halt_all()
        else:
            await self._drop_workers()  # a handed-over server writes nothing
        while self._cleanups:
            await asyncio.gather(*self._cleanups, return_exceptions=True)
        if self._claimed:
            self._claimed = False
            # A server that handed its database over may not write: its lease simply lapses.
            if self._database_is_ours():
                stored = _read_claim(await self._host.cache.get_app_setting_row(CLAIM_KEY))
                if stored is not None and stored.token == self._token:
                    await self._host.cache.delete_app_setting(CLAIM_KEY)

    @property
    def runs_agents(self) -> bool:
        """Whether this server is the one that runs the agents of this database now."""
        return self._claimed and not self._paused

    def also_run(self, job: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Keep ``job`` going beside the agents until they stop with the server."""
        self._beside.append(asyncio.create_task(job(), name="agent-beside"))

    def wake_all(self) -> None:
        """Let every agent look again at its waiting messages, as after a limit changed."""
        for worker, _task in self._workers.values():
            self._host.wake.wake(worker.prefix)

    def usage(self) -> dict[str, dict[str, Reading]]:
        """The last CPU and memory reading of each running conversation, by agent then chat."""
        return self._usage

    async def _sample_usage(self) -> None:
        """Read every running conversation's process tree each ``USAGE_EVERY_S`` and publish the
        readings when they change, while anyone listens to the live stream (a page that opens
        reads them from ``usage`` and starts listening)."""
        published: list[dict[str, object]] | None = None
        while True:
            await asyncio.sleep(USAGE_EVERY_S)
            roots: dict[str, int] = {}
            for agent_id, (worker, task) in list(self._workers.items()):
                if task.done():
                    continue
                for chat_id, runtime in worker.running():
                    if runtime.pid is not None:
                        roots[f"{agent_id}\n{chat_id}"] = runtime.pid
            if self._agg.event_subscriber_count() == 0:
                # Nobody shows them: read no process tree, only forget the stopped ones.
                self._usage = _still_running(self._usage, roots)
                published = None
                continue
            try:
                found = await asyncio.to_thread(self._sampler.read_all, roots)
            except Exception:
                # A reading must never stop the agents; the next tick tries again.
                logger.exception("agent_usage_read_failed")
                continue
            usage: dict[str, dict[str, Reading]] = {}
            for key, reading in found.items():
                agent_id, chat_id = key.split("\n", 1)
                usage.setdefault(agent_id, {})[chat_id] = reading
            self._usage = usage
            payload = usage_payload(usage)
            if payload != published and (usage or published):
                published = payload
                await self._host.publish({"type": "agent_usage", "agents": payload})

    async def _halt_all(self) -> None:
        for agent_id in list(self._workers):
            await self._halt(agent_id, INTERRUPTED)

    def state_of(self, agent_id: str) -> str:
        worker = self._workers.get(agent_id)
        return worker[0].state if worker is not None else "stopped"

    def current_progress(self, agent_id: str, chat_id: str | None = None) -> ProgressView | None:
        """What the agent's running turn in ``chat_id`` has shown so far (its first running turn
        without a chat), or None when it is not answering there."""
        worker = self._workers.get(agent_id)
        return worker[0].current_progress(chat_id) if worker is not None else None

    def held_back(self, agent_id: str) -> frozenset[str]:
        """The agent's conversations with a message waiting for one of its running ones."""
        worker = self._workers.get(agent_id)
        return worker[0].held_back if worker is not None else frozenset()

    def running_conversations(self, agent_id: str) -> list[tuple[str, Runtime]]:
        """The chat and runtime of each of the agent's running conversations."""
        worker = self._workers.get(agent_id)
        return worker[0].running() if worker is not None and not worker[1].done() else []

    def models_of(self, agent_id: str) -> tuple[ModelChoice, ...] | None:
        """The models a running agent's provider offers; None when it is not running or its
        runtime cannot switch without a restart."""
        worker = self._workers.get(agent_id)
        return worker[0].models() if worker is not None and not worker[1].done() else None

    def count_asks(self) -> int:
        """Tool calls waiting for the person's Allow or Deny, across every agent."""
        return sum(
            1
            for worker, task in self._workers.values()
            if not task.done()
            for p in worker.progresses()
            if p.asking
        )

    def answer_ask(self, chat_id: str, ask_id: str, *, allow: bool) -> bool:
        """Settle a tool call waiting for the person in ``chat_id``; False when none waits."""
        for worker, task in self._workers.values():
            progress = worker.current_progress(chat_id)
            if not task.done() and progress is not None and worker.answer_ask(ask_id, allow=allow):
                return True
        return False

    async def switch(self, agent_id: str) -> bool:
        """Give a running agent its saved mode and model in the same session; False when it is
        not running or its runtime cannot (the caller restarts it)."""
        worker = self._workers.get(agent_id)
        row = await self._host.cache.agents.get_managed_agent(agent_id)
        if worker is None or worker[1].done() or row is None:
            return False
        return worker[0].switch(row)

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
        await self._host.cache.agents.update_managed_agent(agent_id, enabled=True)
        await self._launch(agent_id)

    async def stop_agent(self, agent_id: str) -> None:
        await self._require(agent_id)
        await self._host.cache.agents.update_managed_agent(agent_id, enabled=False)
        await self._halt(agent_id, STOPPED_MID_TURN)

    async def restart_agent(
        self, agent_id: str, *, before_start: Callable[[], Awaitable[None]] | None = None
    ) -> None:
        """Stop the agent and start it again; ``before_start`` runs while it is stopped, so a
        change it writes (a new runtime clears the session) is never overwritten by the old run."""
        await self._require(agent_id)
        await self._halt(agent_id, RESTARTED_MID_TURN)
        if before_start is not None:
            try:
                await before_start()
            except BaseException:
                # The change was refused and rolled back: the agent runs on as it was, unless a
                # Stop came in meanwhile, which turned it off for good. The refusal stays the
                # error even when starting it again fails too.
                try:
                    row = await self._host.cache.agents.get_managed_agent(agent_id)
                    if row is not None and row.enabled:
                        await self._launch(agent_id)
                except Exception:
                    logger.exception("agent_relaunch_failed", extra={"agent_id": agent_id})
                raise
            # A start that came in meanwhile read the old settings: it gives way to this one.
            await self._halt(agent_id, RESTARTED_MID_TURN)
        await self._host.cache.agents.update_managed_agent(agent_id, enabled=True)
        await self._launch(agent_id)

    async def stop_answer(self, agent_id: str, turn_id: str | None = None) -> None:
        """End the answer the agent is writing for good; it takes the next message.

        A runtime that can interrupt a turn stops just the turn and keeps its session (what was
        written is kept); otherwise, or when the turn does not end within ``SOFT_STOP_S``, that
        conversation's session is stopped (it resumes on the next message) and the turn's
        messages show as stopped. Without ``turn_id`` every answer the agent is writing stops;
        with it only that turn, and when it has ended a later one goes on.
        """
        await self._require(agent_id)
        entry = self._workers.get(agent_id)
        if entry is None:
            return
        # Taken before the wait: a turn started meanwhile is a later message, not one stopped.
        targets = [turn_id] if turn_id is not None else entry[0].turn_ids()
        if await entry[0].stop_turn(SOFT_STOP_S, turn_id):
            return
        for target in targets:
            if target in entry[0].turn_ids():
                await entry[0].end_conversation(target, STOPPED_BY_YOU)

    async def resume_chat(self, chat_id: str) -> None:
        """Let a chat paused by the reply limit run again, its reply count back at zero."""
        cache = self._host.cache
        await cache.agents.update_chat(chat_id, reply_count=0, paused_at=None)
        for member in await cache.agents.list_chat_members(chat_id):
            self._host.wake.wake(member.prefix)
        await self._host.publish({"type": "agent_chat", "chat": chat_id, "change": "status"})

    async def _require(self, agent_id: str) -> None:
        if await self._host.cache.agents.get_managed_agent(agent_id) is None:
            raise NotFoundError(f"managed agent not found: {agent_id}")

    async def _launch(self, agent_id: str) -> None:
        """Run the agent's worker unless one already runs; checked under the lock, so two
        starts at once never leave a worker no one tracks or stops."""
        if not self._claimed:
            raise ConfigError("agents run in another NotesMCP server on this database")
        async with self._lock:
            running = self._workers.get(agent_id)
            if running is not None and not running[1].done():
                return
            row = await self._host.cache.agents.get_managed_agent(agent_id)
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
        try:
            await worker.close_working_turns(reason, settle=settle)
            await self._host.cache.agents.update_managed_agent(agent_id, state="stopped")
        except (ClaimLostError, DatabaseBusyError):
            # Another server runs the agents now, or this one handed its database over: the next
            # owner closes what was left.
            return
        await self._host.publish({"type": "agent_session", "id": agent_id, "state": "stopped"})

    def _database_is_ours(self) -> bool:
        """False once this server handed its Postgres database to a replacement."""
        try:
            self._host.cache.ensure_accepts_writes()
        except DatabaseBusyError:
            return False
        return True

    async def _claim(self, *, quiet: bool = False) -> bool:
        """Record this process as the one running agents; False if another live one is.

        Never while this server is handing its database over or has handed it over: the server
        that holds the database runs the agents.
        """
        cache = self._host.cache
        if not self._database_is_ours():
            return False
        value = json.dumps(
            {
                "pid": os.getpid(),
                "host": _HOST,
                "token": self._token,
                "since": datetime.now(UTC).isoformat(),
            }
        )
        async with cache.transaction():
            row = await cache.get_app_setting_row(CLAIM_KEY)
            other = _read_claim(row)
            # Taken only if the row is still what was read: a renewal that lands in between wins.
            taken = not (other is not None and other.holds(datetime.now(UTC))) and (
                await cache.set_app_setting_if_unchanged(CLAIM_KEY, value, expected=row)
            )
        if not taken:
            if not quiet:
                pid = other.pid if other is not None else None
                refusal = ConfigError(
                    f"agents are already run by another NotesMCP server (process {pid}) "
                    "on this database; managed agents start here once it stops"
                )
                logger.error(str(refusal), extra={"other_pid": pid})
            return False
        self._claim_value = value
        self._claimed = True
        return True

    async def keep_claim(self) -> None:
        """Inside a write block: renew this server's claim, or stop its agents and raise
        ``ClaimLostError`` when another server holds it, so the block writes nothing."""
        value = self._claim_value
        if self._claimed and value is not None:
            if await self._host.cache.stamp_app_setting(CLAIM_KEY, value):
                return
            self._claimed = False
            self._track(
                asyncio.get_running_loop().create_task(self._give_up(), name="agent-claim-lost")
            )
        raise ClaimLostError("another NotesMCP server runs the managed agents on this database")

    async def _renew(self) -> None:
        """Keep the lease. Stop the agents here if another server took the claim, when this
        server hands its database over, or before the lease runs out while it cannot be renewed
        (they start again once it can). Without the claim, take it once it lapses."""
        cache = self._host.cache
        renewed = time.monotonic()
        while True:
            await asyncio.sleep(CLAIM_RENEW_S)
            if not self._claimed:
                try:
                    if await self._claim(quiet=True):
                        renewed = time.monotonic()
                        logger.info("agent_claim_taken_over")
                        await self._begin_running()
                except Exception:
                    # The database refused (a handoff again) or failed: try on the next tick. A
                    # claim taken but not started is renewed, and starts once renewal works; a
                    # paused supervisor has no workers, so drop any that did start.
                    logger.exception("agent_claim_retry_failed")
                    if self._claimed:
                        await self._drop_workers()
                        self._paused = True
                continue
            if not self._database_is_ours():
                # Handing the database over: the new server runs the agents once this lease
                # lapses, so stop them here now rather than let both run a turn.
                if not self._paused:
                    logger.warning("agents_stopped_database_handed_over")
                    self._paused = True
                    await self._drop_workers()
                continue
            try:
                async with cache.transaction():
                    await self.keep_claim()
            except ClaimLostError:
                continue
            except Exception:
                logger.exception("agent_claim_renewal_failed")
                deadline = max(CLAIM_LEASE.total_seconds() - CLAIM_RENEW_S, CLAIM_RENEW_S)
                if not self._paused and time.monotonic() - renewed >= deadline:
                    logger.error("agent_claim_not_renewed_stopping_agents")
                    self._paused = True
                    await self._drop_workers()
                continue
            renewed = time.monotonic()
            if self._paused:
                try:
                    await self._launch_enabled()
                except Exception:
                    # Stay paused, without half the workers: the next renewal tries again.
                    logger.exception("agent_launch_after_renewal_failed")
                    await self._drop_workers()
                    continue
                self._paused = False

    async def _give_up(self) -> None:
        """Another server holds the claim: stop the agents here without writing anything."""
        logger.error(
            "another NotesMCP server took over the managed agents on this database; "
            "they stop in this one"
        )
        # The renewer keeps running: it takes the claim back once the other server lets it lapse.
        self._claimed = False
        await self._drop_workers()

    async def _drop_workers(self) -> None:
        """Cancel every worker and end its session, writing nothing (the database is not ours,
        or not reachable); the next owner closes the turns they left.

        The ending runs as its own tracked task: cancelling the caller (stop() cancels the
        renewer) cannot cut it short, and stop() waits for it.
        """
        async with self._lock:
            entries, self._workers = list(self._workers.values()), {}
        if entries:
            await asyncio.shield(self._track(asyncio.create_task(self._end_workers(entries))))

    def _track(self, task: asyncio.Task[None]) -> asyncio.Task[None]:
        self._cleanups.add(task)
        task.add_done_callback(self._cleanups.discard)
        return task

    @staticmethod
    async def _end_workers(entries: list[tuple[ManagedAgent, asyncio.Task[None]]]) -> None:
        for worker, task in entries:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, ClaimLostError):
                await task
            await worker.shutdown()


def _still_running(
    usage: dict[str, dict[str, Reading]], roots: Mapping[str, int]
) -> dict[str, dict[str, Reading]]:
    """``usage`` without the conversations that are no longer running."""
    kept: dict[str, dict[str, Reading]] = {}
    for agent_id, chats in usage.items():
        running = {c: r for c, r in chats.items() if f"{agent_id}\n{c}" in roots}
        if running:
            kept[agent_id] = running
    return kept


__all__ = ["CLAIM_KEY", "Supervisor"]
