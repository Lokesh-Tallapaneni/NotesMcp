"""One managed agent: its runtime, its inbox, and what happens when a turn fails.

The worker takes the oldest unread message addressed to the agent's key, runs it as one turn of
the long-lived session, sends the final text back to the sender and marks the message read. A
hang or crash restarts the session with resume and retries the message once; a second failure
tells the sender. Agent-to-agent threads pause after ``pair_limit`` replies.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agent_sessions.runtime import Runtime, RuntimeConfig, TurnError, TurnResult
from notesmcp.agents import messaging
from notesmcp.core.errors import NotesMCPError

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache import StoredManagedAgent, StoredTurn
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)

# The credential row holding a managed agent's API key: source "agent-session:<id>", key "token".
TOKEN_SOURCE_PREFIX: Final = "agent-session:"
TOKEN_KEY: Final = "token"
DEFAULT_IDLE_S: Final = 120.0
DEFAULT_CAP_S: Final = 900.0
DEFAULT_PAIR_LIMIT: Final = 20
CRASH_LIMIT: Final = 3
CRASH_WINDOW_S: Final = 300.0
RECHECK_S: Final = 5.0
INTERRUPTED: Final = "the server stopped during this turn"
STOPPED_MID_TURN: Final = "the agent was stopped during this turn"
RESTARTED_MID_TURN: Final = "the agent was restarted during this turn"
_SHORTENED: Final = "\n\n[Reply shortened to fit the 64 KiB message limit.]"
_PERSON_LABEL: Final = "the person using NotesMCP on this computer"
_ANSWER_GOES_BACK: Final = (
    "Your answer is delivered to {to} automatically, so just answer here. "
    "Use NotesMCP's send_message only to write to a different agent."
)
# Agents otherwise thank each other until the pair pauses; a person always gets an answer.
NO_REPLY: Final = "NO_REPLY"
_MAY_END_THREAD: Final = (
    f" If it needs no answer, such as thanks or an acknowledgement, answer only {NO_REPLY} "
    "and nothing is sent."
)
_NOTICE: Final[dict[str, str]] = {
    "idle": "it stopped responding",
    "cap": "it stopped responding",
    "crashed": "it stopped unexpectedly",
}

RuntimeFactory = Callable[[RuntimeConfig], Runtime]
Publish = Callable[[dict[str, Any]], Awaitable[None]]


def token_source(agent_id: str) -> str:
    return f"{TOKEN_SOURCE_PREFIX}{agent_id}"


def pair_of(a: str, b: str) -> str:
    """The thread between two agents, the same whichever of them sends."""
    first, second = sorted((a, b))
    return f"{first}|{second}"


def fit_reply(text: str) -> str:
    """``text`` cut to the message size limit, saying so when it was cut."""
    data = text.encode("utf-8")
    if len(data) <= messaging.MAX_BODY_BYTES:
        return text
    room = messaging.MAX_BODY_BYTES - len(_SHORTENED.encode("utf-8"))
    return data[:room].decode("utf-8", errors="ignore") + _SHORTENED


@dataclass(frozen=True, slots=True)
class AgentHost:
    """What every worker shares with the supervisor."""

    cache: UnifiedCache
    wake: WakeRegistry
    credentials: CredentialStore
    publish: Publish
    runtimes: Mapping[str, RuntimeFactory]
    mcp_url: str
    state_root: Path
    pair_limit: int


class ManagedAgent:
    """The worker for one ``managed_agents`` row; ``run`` is its task body."""

    def __init__(self, host: AgentHost, row: StoredManagedAgent) -> None:
        self._host = host
        self._row = row
        self._runtime: Runtime | None = None
        self._session_ref = row.session_ref
        self._crashes: collections.deque[float] = collections.deque()
        self.state = "stopped"

    @property
    def agent_id(self) -> str:
        return self._row.id

    @property
    def runtime(self) -> Runtime | None:
        return self._runtime

    @property
    def _prefix(self) -> str:
        return self._row.key_prefix

    def _setting(self, name: str, default: float) -> float:
        value = self._row.settings.get(name)
        return float(value) if isinstance(value, int | float) and value > 0 else default

    async def run(self) -> None:
        try:
            await self.close_working_turns()
            if not await self._boot():
                return
            while self.state != "failed":
                async with self._host.wake.waiting(self._prefix) as event:
                    message = await self._next_message()
                    if message is None:
                        with contextlib.suppress(TimeoutError):
                            await asyncio.wait_for(event.wait(), RECHECK_S)
                        continue
                await self._answer(message)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            # A bug here must not take the server down; the agent shows it on the Agents page.
            logger.exception("agent_worker_failed", extra={"agent_id": self.agent_id})
            await self._fail(f"stopped by an internal error: {e}")

    async def shutdown(self) -> None:
        """Stop the session's process tree; the worker task is already cancelled."""
        runtime, self._runtime = self._runtime, None
        if runtime is not None:
            await asyncio.to_thread(runtime.stop)

    async def _set_state(
        self, state: str, *, error: str | None = None, turn: str | None = None
    ) -> None:
        self.state = state
        fields: dict[str, Any] = {"state": state}
        if state == "failed":
            fields["last_error"] = error
        elif state == "idle":
            fields["last_error"] = None
        await self._host.cache.update_managed_agent(self.agent_id, **fields)
        event: dict[str, Any] = {"type": "agent_session", "id": self.agent_id, "state": state}
        if turn is not None:
            event["turn"] = turn
        await self._host.publish(event)

    async def _fail(self, error: str) -> None:
        logger.warning("agent_failed", extra={"agent_id": self.agent_id, "error": error})
        await self.shutdown()
        await self._set_state("failed", error=error)

    async def close_working_turns(self, reason: str = INTERRUPTED) -> None:
        """End a turn this agent left ``working``; its message stays unacked for the next start."""
        for turn in await self._host.cache.list_working_agent_turns():
            if turn.agent_id == self.agent_id:
                await self._host.cache.update_agent_turn(turn.id, outcome="failed", error=reason)

    async def _boot(self) -> bool:
        """Start the session (resuming the last one); False after failing the agent."""
        row = self._row
        factory = self._host.runtimes.get(row.runtime)
        if factory is None:
            await self._fail(f"{row.runtime} agents are not supported by this server")
            return False
        workdir = Path(row.workdir)
        if not workdir.is_dir():
            await self._fail(f"its working folder {workdir} no longer exists")
            return False
        token = await self._host.credentials.get(token_source(self.agent_id), TOKEN_KEY)
        if not token:
            await self._fail("its key is missing; delete the agent and create it again")
            return False
        await self._set_state("starting")
        model = row.settings.get("model")
        config = RuntimeConfig(
            workdir=workdir,
            state_dir=self._host.state_root / self.agent_id,
            permission_mode=row.permission_mode,
            mcp_url=self._host.mcp_url,
            mcp_token=token,
            model=model if isinstance(model, str) and model else None,
            session_ref=self._session_ref,
        )
        runtime = factory(config)
        try:
            await asyncio.to_thread(runtime.start)
        except TurnError as e:
            await asyncio.to_thread(runtime.stop)
            await self._fail(e.message)
            return False
        self._runtime = runtime
        await self._save_session_ref(runtime.session_ref)
        await self._set_state("idle")
        return True

    async def _save_session_ref(self, ref: str | None) -> None:
        if ref and ref != self._session_ref:
            self._session_ref = ref
            await self._host.cache.update_managed_agent(self.agent_id, session_ref=ref)

    async def _next_message(self) -> messaging.Message | None:
        """The oldest unread message whose thread is not paused."""
        cache = self._host.cache
        unread = await messaging.recv(
            cache, self._host.wake, recipient_prefix=self._prefix, limit=messaging.MAX_LIST_LIMIT
        )
        for message in unread:
            if not await cache.is_pair_paused(pair_of(message.from_prefix, self._prefix)):
                return message
        return None

    async def _is_person(self, prefix: str) -> bool:
        if prefix == messaging.LOOPBACK_PREFIX:
            return True
        key = await self._host.cache.get_active_api_key(prefix)
        return key is not None and key.get("kind") == "person"

    async def _frame(self, message: messaging.Message, *, person: bool) -> str:
        sender = message.from_prefix
        ending = "" if person else _MAY_END_THREAD
        if sender == messaging.LOOPBACK_PREFIX:
            label, to = _PERSON_LABEL, "them"
        else:
            agent = await self._host.cache.get_agent(sender)
            name = str(agent["display_name"]) if agent else sender
            label = sender if name == sender else f"{name} ({sender})"
            to = name
        # Without this an agent hunts for a way to send its answer back.
        return f"Message from {label}:\n{message.body}\n\n{_ANSWER_GOES_BACK.format(to=to)}{ending}"

    async def _answer(self, message: messaging.Message) -> None:
        cache = self._host.cache
        person = await self._is_person(message.from_prefix)
        if person:
            await self._reset_my_pairs()
        attempt = await cache.count_agent_turn_attempts(self.agent_id, message.id) + 1
        turn = await cache.add_agent_turn(
            self.agent_id,
            message_id=message.id,
            peer=message.from_prefix,
            attempt=attempt,
            prune_ended_before=_retention_cutoff(),
        )
        await self._set_state("working", turn=turn.id)
        runtime = self._runtime
        if runtime is None or not runtime.alive:
            await self._turn_failed(turn, message, TurnError("crashed", "the session had ended"))
            return
        text = await self._frame(message, person=person)
        try:
            result = await asyncio.to_thread(
                runtime.run_turn,
                text,
                idle_s=self._setting("idle_s", DEFAULT_IDLE_S),
                cap_s=self._setting("cap_s", DEFAULT_CAP_S),
            )
        except TurnError as e:
            await self._turn_failed(turn, message, e)
            return
        await self._turn_done(turn, message, result, person=person)

    async def _turn_done(
        self, turn: StoredTurn, message: messaging.Message, result: TurnResult, *, person: bool
    ) -> None:
        cache = self._host.cache
        await self._save_session_ref(result.session_ref)
        reply_id = None
        text = result.text.strip()
        # Only the first line counts: Hermes appends its own notice after the marker.
        if text and not person and text.splitlines()[0].strip().rstrip(".") == NO_REPLY:
            text = ""
        if text and message.from_prefix not in result.sent_to:
            reply_id = await self._send(message.from_prefix, fit_reply(text), reply_to=message.id)
        await messaging.ack(cache, prefix=self._prefix, message_id=message.id)
        await cache.update_agent_turn(turn.id, outcome="done", reply_message_id=reply_id)
        if not person:
            await self._count_reply(pair_of(message.from_prefix, self._prefix))
        await self._set_state("idle")

    async def _turn_failed(
        self, turn: StoredTurn, message: messaging.Message, error: TurnError
    ) -> None:
        final = error.kind == "refused" or turn.attempt >= 2
        outcome = "timed_out" if error.kind in ("idle", "cap") and not final else "failed"
        await self._host.cache.update_agent_turn(turn.id, outcome=outcome, error=error.message)
        logger.warning(
            "agent_turn_failed",
            extra={"agent_id": self.agent_id, "kind": error.kind, "attempt": turn.attempt},
        )
        if final:
            await messaging.ack(self._host.cache, prefix=self._prefix, message_id=message.id)
            reason = _NOTICE.get(error.kind) or error.message.rstrip(".")
            await self._send(
                message.from_prefix, f"{self._row.name} could not answer: {reason}.", reply_to=None
            )
        if error.kind == "refused":
            await self._set_state("idle")
            return
        await self.shutdown()
        if error.kind == "crashed" and self._crashed_too_often():
            await self._fail(f"it stopped unexpectedly {CRASH_LIMIT} times in 5 minutes")
            return
        await self._boot()

    def _crashed_too_often(self) -> bool:
        now = time.monotonic()
        self._crashes.append(now)
        while self._crashes and now - self._crashes[0] > CRASH_WINDOW_S:
            self._crashes.popleft()
        return len(self._crashes) >= CRASH_LIMIT

    async def _send(self, to: str, body: str, *, reply_to: str | None) -> str | None:
        try:
            sent = await messaging.send(
                self._host.cache,
                self._host.wake,
                from_prefix=self._prefix,
                to_prefix=to,
                body=body,
                reply_to=reply_to,
                publish_event=self._host.publish,
            )
        except NotesMCPError as e:
            # The sender may have been deleted or revoked since; the turn itself still counts.
            logger.warning(
                "agent_reply_not_sent", extra={"agent_id": self.agent_id, "error": str(e)}
            )
            return None
        return sent.id

    async def _count_reply(self, pair: str) -> None:
        cache = self._host.cache
        if await cache.record_pair_reply(pair) >= self._host.pair_limit:
            await cache.set_pair_paused(pair, True)
            await self._host.publish({"type": "agent_pair", "pair": pair, "paused": True})

    async def _reset_my_pairs(self) -> None:
        cache = self._host.cache
        for pair in await cache.list_counted_pairs():
            if self._prefix in pair.split("|"):
                await cache.clear_pair_replies(pair)


def _retention_cutoff() -> str:
    return (datetime.now(UTC) - messaging.ACKED_MESSAGE_RETENTION).isoformat()


__all__ = [
    "DEFAULT_PAIR_LIMIT",
    "INTERRUPTED",
    "NO_REPLY",
    "RESTARTED_MID_TURN",
    "STOPPED_MID_TURN",
    "TOKEN_KEY",
    "TOKEN_SOURCE_PREFIX",
    "AgentHost",
    "ManagedAgent",
    "RuntimeFactory",
    "fit_reply",
    "pair_of",
    "token_source",
]
