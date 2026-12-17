"""One managed agent: its runtime, its inbox, and what happens when a turn fails.

The worker takes the oldest unread message addressed to the agent's key (with every later
unread message the person sent it in the same chat), runs them as one turn of the long-lived
session, posts the final text back into that chat and marks the messages read. In a pair or
group chat the turn also gets the chat's messages the agent missed. A hang or crash restarts the
session with resume and retries once; a second failure tells the sender. A chat in Auto pauses
after ``pair_limit`` replies between agents.
"""

from __future__ import annotations

import asyncio
import collections
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.fence import fence, fence_note, new_marker
from notesmcp.agent_sessions.mentioned import mentioned_items
from notesmcp.agent_sessions.progress import ProgressPump, ProgressView, TurnProgress
from notesmcp.agent_sessions.runtime import (
    AsksPerson,
    Interruptible,
    ModelChoice,
    Runtime,
    RuntimeConfig,
    RuntimeFactory,
    Switchable,
    ToolAnswer,
    ToolAsk,
    TurnError,
    TurnResult,
    limited_error,
)
from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import DuplicateAskError, NotesMCPError

if TYPE_CHECKING:
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.cache import StoredChat, StoredChatMessage, StoredManagedAgent, StoredTurn
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.core.clock import LocalDay
    from notesmcp.credentials.store import CredentialStore

logger = logging.getLogger(__name__)

# The credential row holding a managed agent's API key: source "agent-session:<id>", key "token".
TOKEN_SOURCE_PREFIX: Final = "agent-session:"
TOKEN_KEY: Final = "token"
DEFAULT_IDLE_S: Final = 120.0
DEFAULT_CAP_S: Final = 900.0
# How long a tool call waits for the person's Allow or Deny before it is refused: past the
# phone's 15-minute check, so its notification still leaves time to answer.
ASK_WAIT_S: Final = 1800.0
DENIED_BY_YOU: Final = "The person denied this tool call in the chat. Do without it."
NO_ANSWER: Final = "The person did not answer within 30 minutes, so this tool call was refused."
MODE_CHANGED: Final = (
    "The person changed your permissions while this tool call waited, so it was refused. "
    "Ask again if you still need it."
)
AGENT_STOPPED: Final = "The agent was stopped while this tool call waited, so it was refused."
DEFAULT_PAIR_LIMIT: Final = 20
CRASH_LIMIT: Final = 3
CRASH_WINDOW_S: Final = 300.0
RECHECK_S: Final = 5.0
# After a wake-up, an idle agent waits this long so a burst of messages becomes one turn.
ADMISSION_DELAY_S: Final = 0.25
# A usage limit that names no reset time is tried again after this; a named one waits at most
# a day, so a wrong reset time cannot park the agent for good.
LIMIT_RECHECK_S: Final = 30 * 60.0
LIMIT_WAIT_MAX_S: Final = 24 * 3600.0
# A reset time already past is stale (a refused request does not refresh it): try in a minute.
LIMIT_STALE_WAIT_S: Final = 60.0
INTERRUPTED: Final = "the server stopped during this turn"
STOPPED_MID_TURN: Final = "the agent was stopped during this turn"
RESTARTED_MID_TURN: Final = "the agent was restarted during this turn"
STOPPED_BY_YOU: Final = "stopped by you"
RESUMED_NOTE: Final = (
    "You were stopped part way through answering this before. If you already sent part of "
    "your answer, do not send it again: carry on from where you stopped.\n\n"
)
_CUT_SHORT: Final = frozenset({INTERRUPTED, STOPPED_MID_TURN, RESTARTED_MID_TURN})
_SHORTENED: Final = "\n\n[Reply shortened to fit the 64 KiB message limit.]"
_PERSON_LABEL: Final = "the person using NotesMCP on this computer"
_PERSON_NAME: Final = "The person"
CONTEXT_HEAD: Final = "since you last spoke:"
# A new message (not a reply) from an agent this one asked counts as its answer this long after.
ANSWER_WINDOW: Final = timedelta(minutes=30)
_CONTEXT_WRITERS: Final = "the chat, one message per line, each after its writer's name"
# How far back an answer is traced to the person's request (ask, answer, ask again, ...).
_ASK_CHAIN_MAX: Final = 5
CONTEXT_MAX_POSTS: Final = 20
CONTEXT_MAX_BYTES: Final = 8 * 1024
# After a runtime switch, each chat's first turn gets this much of its history (as Goose's ACP
# handoff memo does); a switch older than HANDOFF_WINDOW is not repeated.
HANDOFF_MAX_POSTS: Final = 60
HANDOFF_MAX_BYTES: Final = 16 * 1024
HANDOFF_WINDOW: Final = timedelta(days=7)
_HANDOFF_HEAD: Final = (
    "You take over as {name} from {source}, which answered for it until {when}. You start a new "
    "session without its memory, so here are the recent messages in {where}, oldest first:"
)
_ANSWER_GOES_BACK: Final = (
    "Your answer is delivered to {to} automatically, so just answer here. "
    "Use NotesMCP's send_message only to write to a different agent."
)
# Agents otherwise thank each other until the pair pauses; a person always gets an answer.
NO_REPLY: Final = "NO_REPLY"
# One session spans all of an agent's chats; without this it carries one chat into another.
_WHICH_CHAT: Final = (
    "This message is in {where}. Your other chats are separate: answer for this one.\n\n"
)
_MAY_END_THREAD: Final = (
    f" If it needs no answer, such as thanks or an acknowledgement, answer only {NO_REPLY} "
    "and nothing is sent."
)
# Warned one answer ahead, so the agent wraps up instead of being cut off (as LibreChat does).
_LAST_HOP: Final = (
    " After this answer, more messages between you and {to} wait for the owner to send them, "
    "so wrap up or say what you need from the owner."
)
_NOTICE: Final[dict[str, str]] = {
    "idle": "it stopped responding",
    "cap": "it stopped responding",
    "crashed": "it stopped unexpectedly",
}

NOT_SENT: Final = "{name}'s answer was not sent: {why}."
NOT_REACHED: Final = "{name}'s answer did not reach {to}: {why}."
_NOT_SENT_WHY: Final[dict[str, str]] = {
    "pending_limit_exceeded": "too many of its messages to {to} are still unread",
    "message_too_large": "it was too long",
}

Publish = Callable[[dict[str, Any]], Awaitable[None]]


class ClaimLostError(Exception):
    """Another server holds the claim on the managed agents: this one must not write a turn."""


def _model_of(row: StoredManagedAgent) -> str | None:
    """The model the person chose for the agent; None leaves it to the provider."""
    model = row.settings.get("model")
    return model if isinstance(model, str) and model else None


def token_source(agent_id: str) -> str:
    return f"{TOKEN_SOURCE_PREFIX}{agent_id}"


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
    local_day: LocalDay
    # Called first in each write block that records a turn's outcome: it renews this server's
    # claim, or raises ClaimLostError so another server's work is never overwritten.
    keep_claim: Callable[[], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Batch:
    """What one turn answers: ``rows`` from one sender in one chat, plus notices that ride along."""

    chat: StoredChat
    rows: tuple[StoredChatMessage, ...]
    notices: tuple[StoredChatMessage, ...]
    person: bool
    # The person's message this agent's answer serves: the rows answer a question the agent asked
    # another agent while working on it, so the answer goes to the person, not the sender.
    for_person: StoredChatMessage | None = None
    # An earlier turn on these rows was cut short by a stop or restart, so this is a second go.
    resumed: bool = False

    @property
    def first(self) -> StoredChatMessage:
        return self.rows[0]

    @property
    def last(self) -> StoredChatMessage:
        return self.rows[-1]

    @property
    def answers(self) -> StoredChatMessage:
        """The message the turn's answer goes back to."""
        return self.for_person or self.last


class ManagedAgent:
    """The worker for one ``managed_agents`` row; ``run`` is its task body."""

    def __init__(self, host: AgentHost, row: StoredManagedAgent) -> None:
        self._host = host
        self._row = row
        self._runtime: Runtime | None = None
        self._session_ref = row.session_ref
        self._crashes: collections.deque[float] = collections.deque()
        self._progress: TurnProgress | None = None
        self._pump: ProgressPump | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # The tool call waiting for the person: its id and the future their answer resolves.
        self._asking: tuple[str, asyncio.Future[ToolAnswer]] | None = None
        # How long to wait out a usage limit, and whether the sender was told about this one.
        self._limit_wait_s: float | None = None
        self._limit_told = False
        # The running turn's id and the event set when it ends; a soft stop waits on that turn's
        # own event, never on whichever turn comes next.
        self._turn: tuple[str, asyncio.Event] | None = None
        self._stop_asked = False
        self.state = "stopped"

    @property
    def agent_id(self) -> str:
        return self._row.id

    @property
    def runtime(self) -> Runtime | None:
        return self._runtime

    def models(self) -> tuple[ModelChoice, ...] | None:
        """The provider's models while the session runs; None when it cannot switch live."""
        runtime = self._runtime
        return runtime.models() if isinstance(runtime, Switchable) else None

    @property
    def current_turn_id(self) -> str | None:
        """The id of the turn running now, or None between turns."""
        return self._turn[0] if self._turn is not None else None

    def answer_ask(self, ask_id: str, *, allow: bool) -> bool:
        """Settle the tool call ``ask_id`` that waits for the person; False when none does."""
        answer = ToolAnswer(allow=True) if allow else ToolAnswer(allow=False, reason=DENIED_BY_YOU)
        return self._settle_ask(answer, ask_id)

    def _settle_ask(self, answer: ToolAnswer, ask_id: str | None = None) -> bool:
        """Settle the waiting tool call (only ``ask_id`` when given); False when none waits."""
        asking = self._asking
        if asking is None or asking[1].done() or (ask_id is not None and asking[0] != ask_id):
            return False
        asking[1].set_result(answer)
        return True

    def _ask_from_thread(self, ask: ToolAsk) -> ToolAnswer:
        """The runtime's asker: runs on its turn thread, waits on the event loop."""
        loop = self._loop
        if loop is None:
            return ToolAnswer(allow=False, reason=NO_ANSWER)
        return asyncio.run_coroutine_threadsafe(self._ask(ask), loop).result()

    async def _ask(self, ask: ToolAsk) -> ToolAnswer:
        progress, pump = self._progress, self._pump
        if progress is None or pump is None or self._stop_asked:
            return ToolAnswer(allow=False, reason=DENIED_BY_YOU)
        ask_id = uuid.uuid4().hex[:12]
        decided: asyncio.Future[ToolAnswer] = asyncio.get_running_loop().create_future()
        self._asking = (ask_id, decided)
        at = datetime.now(UTC).isoformat()
        progress.set_asking({"id": ask_id, "label": ask.label, "detail": ask.detail, "at": at})
        await pump.flush_now()
        # The chat list, the Agents badge and the other pages learn of it as of a held message.
        notify = {"kind": "ask", "author": self._row.name, "text": ask.label, "post": ask_id}
        await self._announce_asking(progress.chat_id, notify)
        try:
            answer = await asyncio.wait_for(decided, ASK_WAIT_S)
        except TimeoutError:
            return ToolAnswer(allow=False, reason=NO_ANSWER)
        finally:
            self._asking = None
            progress.set_asking(None)
            await pump.flush_now()
            await self._announce_asking(progress.chat_id, None)
        logger.info("agent_tool_answered", extra={"agent_id": self.agent_id, "allow": answer.allow})
        return answer

    async def _announce_asking(self, chat_id: str, notify: dict[str, str] | None) -> None:
        event: dict[str, object] = {"type": "agent_chat", "chat": chat_id, "change": "asking"}
        if notify is not None:
            event["notify"] = notify
        await self._host.publish(event)

    def switch(self, row: StoredManagedAgent) -> bool:
        """Use ``row``'s mode and model in the running session; False when the runtime cannot
        (the caller restarts the agent). A later boot also starts from ``row``."""
        runtime = self._runtime
        if not isinstance(runtime, Switchable):
            return False
        if row.permission_mode != self._row.permission_mode:
            # A call asked under the old permissions must not be allowed under the new ones.
            self._settle_ask(ToolAnswer(allow=False, reason=MODE_CHANGED))
        self._row = row
        runtime.switch(permission_mode=row.permission_mode, model=_model_of(row))
        return True

    def current_progress(self) -> ProgressView | None:
        """What the running turn has shown so far, or None between turns."""
        progress = self._progress
        return progress.snapshot() if progress is not None else None

    async def stop_turn(self, wait_s: float, turn_id: str | None = None) -> bool:
        """Stop the running turn (only ``turn_id`` when given) and keep the session; False when
        the runtime cannot, or the turn did not end within ``wait_s`` (the caller then stops the
        whole session). True when that turn is already over."""
        runtime, turn = self._runtime, self._turn
        if turn is None or (turn_id is not None and turn[0] != turn_id):
            return True
        if not isinstance(runtime, Interruptible):
            return False
        ended = turn[1]
        # A turn still being framed checks this before it starts the runtime.
        self._stop_asked = True
        # A runtime waiting on the person reads no stop until that wait ends.
        self.answer_ask(self._asking[0] if self._asking else "", allow=False)
        try:
            # One deadline for sending the interrupt and the turn ending: a child that stopped
            # reading its input can block the send itself.
            async with asyncio.timeout(wait_s):
                await asyncio.to_thread(runtime.interrupt)
                await ended.wait()
        except TimeoutError:
            logger.warning("agent_stop_not_honoured", extra={"agent_id": self.agent_id})
            return False
        return True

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
                async with self._host.wake.waiting(self._prefix) as wakeup:
                    batch = await self._next_batch()
                    if batch is None:
                        try:
                            await asyncio.wait_for(wakeup.wait(), RECHECK_S)
                        except TimeoutError:
                            continue
                        # Let the rest of a burst land, so it is one turn (as LibreChat does).
                        await asyncio.sleep(self._setting("admission_delay_s", ADMISSION_DELAY_S))
                        continue
                await self._answer(batch)
                await self._wait_out_limit()
        except asyncio.CancelledError:
            raise
        except ClaimLostError:
            # The server that took the agents over answers instead; nothing is written here.
            logger.warning("agent_worker_claim_lost", extra={"agent_id": self.agent_id})
        except Exception as e:
            # A bug here must not take the server down; the agent shows it on the Agents page.
            logger.exception("agent_worker_failed", extra={"agent_id": self.agent_id})
            await self._fail(f"stopped by an internal error: {e}")

    async def shutdown(self) -> None:
        """Stop the session's process tree; the worker task is already cancelled."""
        # The turn thread may wait on the person; release it so it does not wait out the ask.
        self._settle_ask(ToolAnswer(allow=False, reason=AGENT_STOPPED))
        runtime, self._runtime = self._runtime, None
        if runtime is not None:
            await asyncio.to_thread(runtime.stop)

    async def _set_state(
        self,
        state: str,
        *,
        error: str | None = None,
        turn: str | None = None,
        resume_at: datetime | None = None,
    ) -> None:
        fields: dict[str, Any] = {"state": state}
        if resume_at is not None:
            fields["resume_at"] = resume_at.isoformat()
        if state == "failed":
            fields["last_error"] = error
        elif state == "idle":
            fields["last_error"] = None
        await self._host.cache.update_managed_agent(self.agent_id, **fields)
        # Only once stored, so a read that follows the supervisor's answer finds the same state.
        self.state = state
        event: dict[str, Any] = {"type": "agent_session", "id": self.agent_id, "state": state}
        if turn is not None:
            event["turn"] = turn
        await self._host.publish(event)

    async def _fail(self, error: str) -> None:
        logger.warning("agent_failed", extra={"agent_id": self.agent_id, "error": error})
        await self.shutdown()
        await self._set_state("failed", error=error)

    async def close_working_turns(self, reason: str = INTERRUPTED, *, settle: bool = False) -> None:
        """End a turn this agent left ``working``; its messages stay unacked for the next start.

        ``settle`` marks those messages read instead, so the answer is not tried again: they
        show as failed with ``reason`` and the person can send them again.
        """
        cache = self._host.cache
        async with cache.transaction():
            await self._host.keep_claim()
            for turn in await cache.list_working_agent_turns():
                if turn.agent_id != self.agent_id:
                    continue
                await cache.update_agent_turn(turn.id, outcome="failed", error=reason)
                if settle:
                    await self._settle(await cache.list_turn_message_ids(turn.id))

    async def _settle(self, message_ids: list[str]) -> None:
        chats: set[str] = set()
        for message_id in message_ids:
            row = await self._host.cache.get_chat_message(message_id)
            if row is None:
                continue
            await messaging.ack(self._host.cache, prefix=self._prefix, message_id=message_id)
            chats.add(row.chat_id)
        for chat_id in sorted(chats):
            await messaging.announce_chat(
                self._host.cache, self._host.publish, chat_id=chat_id, change="status"
            )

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
        config = RuntimeConfig(
            workdir=workdir,
            state_dir=self._host.state_root / self.agent_id,
            permission_mode=row.permission_mode,
            mcp_url=self._host.mcp_url,
            mcp_token=token,
            model=_model_of(row),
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
        self._loop = asyncio.get_running_loop()
        if isinstance(runtime, AsksPerson):
            runtime.set_asker(self._ask_from_thread)
        await self._save_session_ref(runtime.session_ref)
        await self._set_state("idle")
        return True

    async def _save_session_ref(self, ref: str | None) -> None:
        if ref and ref != self._session_ref:
            self._session_ref = ref
            await self._host.cache.update_managed_agent(self.agent_id, session_ref=ref)

    async def _next_batch(self) -> Batch | None:
        """The oldest unread message, with the person's later ones in its chat (paused chats are
        left out by the query).

        An agent's later messages in the same chat that serve the same request ride along too;
        notices are never answered on their own.
        """
        cache = self._host.cache
        rows = await cache.list_unread_chat_rows(self._prefix, limit=messaging.MAX_LIST_LIMIT)
        chats: dict[str, StoredChat | None] = {}
        owners: dict[str, bool] = {}
        for row in rows:
            if row.chat_id not in chats:
                chats[row.chat_id] = await cache.get_chat(row.chat_id)
            if row.from_prefix not in owners:
                owners[row.from_prefix] = await chat_routing.is_owner(cache, row.from_prefix)
        notices = tuple(r for r in rows if r.notice)
        for row in rows:
            chat = chats[row.chat_id]
            if row.notice or chat is None:
                continue
            person = owners[row.from_prefix]
            if person:
                batch = tuple(
                    r for r in rows
                    if r.chat_id == row.chat_id and not r.notice and owners[r.from_prefix]
                )  # fmt: skip
                return Batch(chat=chat, rows=batch, notices=notices, person=True)
            for_person = await self._asked_for_person(row)
            batch = await self._same_request(row, rows, for_person)
            return Batch(
                chat=chat, rows=batch, notices=notices, person=False, for_person=for_person
            )
        return None

    async def _same_request(
        self,
        first: StoredChatMessage,
        rows: list[StoredChatMessage],
        for_person: StoredChatMessage | None,
    ) -> tuple[StoredChatMessage, ...]:
        """``first`` and its writer's later unread messages in the chat that serve the same
        person's request, so a burst is one turn and not one per message."""
        serving = for_person.id if for_person is not None else None
        batch = [first]
        for row in rows:
            if row.seq <= first.seq or row.notice or row.chat_id != first.chat_id:
                continue
            if row.from_prefix != first.from_prefix:
                continue
            asked = await self._asked_for_person(row)
            if (asked.id if asked is not None else None) == serving:
                batch.append(row)
        return tuple(batch)

    async def _open_question(self, row: StoredChatMessage) -> str | None:
        """The question ``row`` answers when its writer sent a new message instead of a reply.

        Only this agent's latest message to the writer in the chat, asked within
        ANSWER_WINDOW and not yet answered: a later message from the writer is not an answer.
        """
        asked = await self._host.cache.get_last_question(
            row.chat_id, asker=self._prefix, answerer=row.from_prefix, before_seq=row.seq
        )
        if asked is None:
            return None
        waited = datetime.fromisoformat(row.created_at) - datetime.fromisoformat(asked.created_at)
        return asked.id if waited <= ANSWER_WINDOW else None

    async def _asked_for_person(self, row: StoredChatMessage) -> StoredChatMessage | None:
        """The person's message ``row`` serves: it answers what this agent asked while on it.

        Traced through the turns: the question was sent during a turn on the person's message,
        or during a turn on an earlier such answer. Derived from stored rows, never stored.
        """
        cache = self._host.cache
        reply_to = row.reply_to or await self._open_question(row)
        for _ in range(_ASK_CHAIN_MAX):
            asked = await cache.get_chat_row(reply_to) if reply_to else None
            if asked is None or asked.from_prefix != self._prefix:
                return None
            turn = await cache.find_agent_turn_at(self.agent_id, asked.created_at)
            trigger = await cache.get_chat_row(turn.message_id) if turn is not None else None
            if trigger is None or trigger.chat_id != row.chat_id:
                return None
            if await chat_routing.is_owner(cache, trigger.from_prefix):
                return trigger
            reply_to = trigger.reply_to
        return None

    async def _name(self, prefix: str) -> str:
        return (await self._names([prefix]))[prefix]

    async def _names(self, prefixes: list[str]) -> dict[str, str]:
        """How each prefix is named in a prompt, in two reads however many there are."""
        cache = self._host.cache
        unique = list(dict.fromkeys(prefixes))
        owners = await chat_routing.owners_among(cache, unique)
        registered = await cache.list_agent_names([p for p in unique if p not in owners])
        return {p: _PERSON_NAME if p in owners else registered.get(p, p) for p in unique}

    async def _context(self, batch: Batch, marker: str) -> str:
        """The chat's messages this agent missed since it last spoke, newest kept within caps."""
        chat = batch.chat
        if chat.kind == "direct":
            return ""
        cache = self._host.cache
        seen = next(
            (m.last_seen_message_id for m in await cache.list_chat_members(chat.id)
             if m.prefix == self._prefix),
            None,
        )  # fmt: skip
        rows = await cache.list_chat_context(
            chat.id, self._prefix, after=seen, before=batch.first.id, limit=CONTEXT_MAX_POSTS
        )
        names = await self._names([row.from_prefix for row in rows])
        lines = _newest_within(
            [f"{names[row.from_prefix]}: {' '.join(row.body.split())}" for row in rows],
            CONTEXT_MAX_BYTES,
        )
        if not lines:
            return ""
        where = chat.name or await self._pair_label(chat)
        # One body per line (whitespace collapsed), so a body cannot start a line of its own.
        block = fence("\n".join(lines), marker=marker, writer=_CONTEXT_WRITERS)
        return f"Messages in {where} {CONTEXT_HEAD}\n{block}\n\n"

    async def _handoff(self, batch: Batch, marker: str) -> str:
        """After a runtime switch, the chat's history for the first turn there on the new one."""
        handoff = self._row.settings.get("handoff")
        if not isinstance(handoff, dict) or not isinstance(handoff.get("at"), str):
            return ""
        at = handoff["at"]
        cache = self._host.cache
        if datetime.fromisoformat(at) < datetime.now(UTC) - HANDOFF_WINDOW:
            return ""
        if await cache.has_agent_answered_in_chat(self.agent_id, batch.chat.id, since=at):
            return ""
        posts = await cache.list_chat_posts(
            batch.chat.id, before=batch.first.post_id, limit=HANDOFF_MAX_POSTS
        )
        posts = [p for p in posts if p.held is None and not p.notice]
        if not posts:
            return ""
        names = await self._names([p.from_prefix for p in posts])
        lines = _newest_within(
            [f"{names[p.from_prefix]}: {' '.join(p.body.split())}" for p in posts],
            HANDOFF_MAX_BYTES,
        )
        head = _HANDOFF_HEAD.format(
            name=self._row.name,
            source=handoff.get("from") or "another runtime",
            when=self._local_time(at),
            where=await self._chat_place(batch.chat),
        )
        block = fence("\n".join(lines), marker=marker, writer=_CONTEXT_WRITERS)
        return f"{head}\n{block}\n\n"

    async def _members(self, chat: StoredChat) -> str:
        """In a group, who else is in it and what runs each, so a name the person uses resolves."""
        if chat.kind != "group":
            return ""
        cache = self._host.cache
        agents = {a.key_prefix: a for a in await cache.list_managed_agents()}
        members = [m.prefix for m in await cache.list_chat_members(chat.id)]
        owners = await chat_routing.owners_among(cache, members)
        peers = [p for p in members if p != self._prefix and p not in owners]
        named = await self._names(peers)
        cards = await cache.list_agent_cards()
        names: list[str] = []
        for prefix in peers:
            agent = agents.get(prefix)
            line = _member_line(named[prefix], agent, cards.get(prefix), self._limit_text(agent))
            names.append(line)
        others = ", ".join(names) if names else "no other agents"
        return (
            f'Members of "{chat.name}" besides you: {others}. '
            f"{_PERSON_LABEL[0].upper()}{_PERSON_LABEL[1:]} reads the chat too.\n\n"
        )

    def _limit_text(self, agent: StoredManagedAgent | None) -> str | None:
        """'at its usage limit until 14:30' for a peer waiting out its quota, else None."""
        if agent is None or agent.state != "limited":
            return None
        if agent.resume_at is None:
            return "at its usage limit"
        return f"at its usage limit until {self._local_time(agent.resume_at)}"

    async def _role_line(self) -> str:
        """The role the person gave this agent, read on every turn so a change needs no restart."""
        row = await self._host.cache.get_managed_agent(self.agent_id)
        role = row.role if row is not None else None
        return f"Your role here: {role.rstrip('.')}.\n\n" if role else ""

    async def _pair_label(self, chat: StoredChat) -> str:
        members = await self._host.cache.list_chat_members(chat.id)
        named = await self._names([m.prefix for m in members if m.prefix != self._prefix])
        others = list(named.values())
        return f"your chat with {' and '.join(others)}" if others else "this chat"

    async def _chat_place(self, chat: StoredChat) -> str:
        """The chat in words: "your direct chat with the person", "the group chat "Launch""."""
        if chat.kind == "direct":
            return "your direct chat with the person"
        if chat.kind == "group":
            return f'the group chat "{chat.name}"'
        return await self._pair_label(chat)

    async def _frame(self, batch: Batch) -> str:
        marker = new_marker()
        sender = batch.first.from_prefix
        ending = "" if batch.person or batch.for_person else _MAY_END_THREAD
        asked = ""
        if batch.person:
            label, to = _PERSON_LABEL, "them"
        else:
            name = await self._name(sender)
            label = sender if name == sender else f"{name} ({sender})"
            to = name
        if batch.for_person is not None:
            # Without this the agent reads the answer as a new message and ends the thread there.
            to = "them"
            asked = (
                f"{await self._name(sender)} answered what you asked it for {_PERSON_LABEL}, "
                f"who asked you:\n"
                f"{fence(batch.for_person.body, marker=marker, writer=_PERSON_LABEL)}\n\n"
            )
        notices = "".join(f"Notice: {n.body}\n\n" for n in batch.notices)
        if len(batch.rows) == 1:
            body = f"Message from {label}:\n{fence(batch.first.body, marker=marker, writer=label)}"
        else:
            parts = [
                fence(r.body, marker=marker, writer=f"{label} at {self._local_time(r.created_at)}")
                for r in batch.rows
            ]
            body = f"Messages from {label}, in order:\n" + "\n\n".join(parts)
        handoff = await self._handoff(batch, marker)
        context = await self._members(batch.chat) + (handoff or await self._context(batch, marker))
        if batch.person:
            rows = [r.body for r in batch.rows]
            context += await mentioned_items(self._host.cache, rows, marker=marker)
        where = _WHICH_CHAT.format(where=await self._chat_place(batch.chat))
        where += await self._role_line()
        # Without this an agent hunts for a way to send its answer back.
        if not batch.person and _reply_hop(batch) == chat_routing.MAX_HOPS:
            ending += _LAST_HOP.format(to=to)
        return (
            f"{fence_note(marker)}{where}{notices}{context}{asked}"
            f"{RESUMED_NOTE if batch.resumed else ''}{body}\n\n"
            f"{_ANSWER_GOES_BACK.format(to=to)}{ending}"
        )

    def _local_time(self, stamp: str) -> str:
        moment = datetime.fromisoformat(stamp)
        return moment.astimezone(self._host.local_day.zone).strftime("%H:%M")

    async def _take(self, batch: Batch) -> tuple[StoredTurn, Batch] | None:
        """Start a turn on the batch's rows as they are now; None when every row was removed or
        the chat was paused since they were picked.

        One write block: an edit or removal of a queued row lands before it (the turn reads the
        new text) or after it (the row is taken and the edit is refused), never in between.
        """
        cache = self._host.cache
        async with cache.transaction():
            await self._host.keep_claim()
            # A pause saved after the rows were picked still holds: no turn starts in it.
            chat = await cache.get_chat(batch.chat.id)
            if chat is not None and chat.paused_at is not None:
                return None
            rows = tuple(await cache.list_unread_rows_by_id([r.id for r in batch.rows]))
            if not rows:
                return None
            first = rows[0]
            errors = await cache.list_agent_turn_errors(self.agent_id, first.id)
            cut = sum(1 for error in errors if error in _CUT_SHORT)
            # A turn the server or the person cut short was no fault of the agent's: no retry used.
            attempt = len(errors) - cut + 1
            turn = await cache.add_agent_turn(
                self.agent_id,
                message_id=first.id,
                peer=first.from_prefix,
                attempt=attempt,
                prune_ended_before=_retention_cutoff(),
            )
            await cache.link_turn_messages(turn.id, [r.id for r in rows])
        return turn, replace(batch, rows=rows, resumed=cut > 0)

    async def _answer(self, batch: Batch) -> None:
        taken = await self._take(batch)
        if taken is None:
            return
        turn, batch = taken
        self._turn = (turn.id, asyncio.Event())
        self._stop_asked = False
        try:
            await self._set_state("working", turn=turn.id)
            await self._announce(batch)
            try:
                runtime = self._runtime
                if runtime is None or not runtime.alive:
                    raise TurnError("crashed", "the session had ended")
                text = await self._frame(batch)
                if self._stop_asked:
                    raise TurnError("stopped", STOPPED_BY_YOU)
                result = await self._run(runtime, text, turn, batch)
            except TurnError as e:
                await self._turn_failed(turn, batch, e)
            else:
                await self._turn_done(turn, batch, result)
            await self._announce(batch)
        finally:
            running, self._turn = self._turn, None
            if running is not None:
                running[1].set()

    async def _run(self, runtime: Runtime, text: str, turn: StoredTurn, batch: Batch) -> TurnResult:
        """One turn of the runtime, its progress published while it runs and its steps kept."""
        progress = TurnProgress(agent_id=self.agent_id, turn_id=turn.id, chat_id=batch.chat.id)
        pump = ProgressPump(progress, self._host.publish)
        self._progress, self._pump = progress, pump
        pumping = asyncio.create_task(pump.run())
        try:
            return await asyncio.to_thread(
                runtime.run_turn,
                text,
                idle_s=self._setting("idle_s", DEFAULT_IDLE_S),
                cap_s=self._setting("cap_s", DEFAULT_CAP_S),
                on_progress=progress.add,
            )
        except TurnError as e:
            if e.kind == "stopped":
                raise TurnError("stopped", e.message, partial=progress.written()) from e
            raise
        finally:
            pumping.cancel()
            await asyncio.wait({pumping})
            self._progress, self._pump = None, None
            await pump.finish()
            steps = progress.snapshot().steps
            if steps:
                await self._host.cache.set_turn_steps(turn.id, steps)

    async def _announce(self, batch: Batch) -> None:
        """Statuses in the batch's chat changed (a turn started or ended)."""
        await messaging.announce_chat(
            self._host.cache, self._host.publish, chat_id=batch.chat.id, change="status"
        )

    async def _turn_done(self, turn: StoredTurn, batch: Batch, result: TurnResult) -> None:
        cache = self._host.cache
        self._limit_told = False
        last = batch.last
        reply = None
        text = result.text.strip()
        # Only the first line counts: Hermes appends its own notice after the marker.
        to_agent = not batch.person and batch.for_person is None
        if text and to_agent and text.splitlines()[0].strip().rstrip(".") == NO_REPLY:
            text = ""
        # All or nothing: a crash part way would leave an answer whose question is still unread,
        # and a restart would answer it again. Wake-ups and live events wait for the commit.
        async with cache.transaction():
            await self._host.keep_claim()
            await self._save_session_ref(result.session_ref)
            if text and batch.answers.from_prefix not in result.sent_to:
                reply = await self._reply(fit_reply(text), batch)
            await self._ack(batch.rows + batch.notices)
            await cache.mark_member_seen(batch.chat.id, self._prefix, last.id)
            reply_id = reply.messages[0].id if reply is not None else None
            await cache.update_agent_turn(turn.id, outcome="done", reply_message_id=reply_id)
            if reply is not None and not reply.held and to_agent:
                await self._count_reply(batch.chat)
        await self._set_state("idle")

    async def _turn_failed(self, turn: StoredTurn, batch: Batch, error: TurnError) -> None:
        if error.kind == "stopped":
            await self._turn_stopped(turn, batch, error.partial)
            return
        if error.kind == "refused":
            error = limited_error(error.message) or error
        if error.kind == "limited":
            await self._limited(turn, batch, error)
            return
        final = error.kind == "refused" or turn.attempt >= 2
        outcome = "timed_out" if error.kind in ("idle", "cap") and not final else "failed"
        logger.warning(
            "agent_turn_failed",
            extra={"agent_id": self.agent_id, "kind": error.kind, "attempt": turn.attempt},
        )
        async with self._host.cache.transaction():
            await self._host.keep_claim()
            await self._host.cache.update_agent_turn(turn.id, outcome=outcome, error=error.message)
            if final:
                await self._ack(batch.rows)
                reason = _NOTICE.get(error.kind) or error.message.rstrip(".")
                await self._send(
                    [batch.last.from_prefix],
                    f"{self._row.name} could not answer: {reason}.",
                    batch,
                    reply_to=None,
                )
        if error.kind == "refused":
            await self._set_state("idle")
            return
        await self.shutdown()
        if error.kind == "crashed" and self._crashed_too_often():
            await self._fail(f"it stopped unexpectedly {CRASH_LIMIT} times in 5 minutes")
            return
        await self._boot()

    async def _turn_stopped(self, turn: StoredTurn, batch: Batch, partial: str) -> None:
        """The person stopped the turn; the session lives on and nothing is tried again.

        What the agent wrote by then is posted when the answer was for the person, as chat apps
        keep a stopped answer; a stopped answer to another agent is dropped, since stopping it
        is how the person ends an exchange between agents.
        """
        cache = self._host.cache
        text = partial.strip()
        for_person = batch.person or batch.for_person is not None
        async with cache.transaction():
            await self._host.keep_claim()
            reply = await self._reply(fit_reply(text), batch) if text and for_person else None
            await self._ack(batch.rows + batch.notices)
            await cache.mark_member_seen(batch.chat.id, self._prefix, batch.last.id)
            reply_id = reply.messages[0].id if reply is not None else None
            await cache.update_agent_turn(
                turn.id,
                outcome="done" if reply_id else "failed",
                reply_message_id=reply_id,
                error=STOPPED_BY_YOU,
            )
        await self._set_state("idle")

    async def _limited(self, turn: StoredTurn, batch: Batch, error: TurnError) -> None:
        """The account is out of quota: the turn never ran, so it is forgotten and its messages
        stay unread for after the reset; the sender hears once, and no crash is counted."""
        logger.warning(
            "agent_usage_limit",
            extra={"agent_id": self.agent_id, "resume_at": error.resume_at, "error": error.message},
        )
        resume_at = error.resume_at
        wait = LIMIT_RECHECK_S
        if resume_at is not None:
            wait = (resume_at - datetime.now(UTC)).total_seconds()
            if wait <= 0:
                resume_at, wait = None, LIMIT_STALE_WAIT_S
            elif wait > LIMIT_WAIT_MAX_S:
                resume_at, wait = None, LIMIT_WAIT_MAX_S
        self._limit_wait_s = wait
        if not self._limit_told:
            self._limit_told = True
            when = (
                f"will answer at {self._local_time(resume_at.isoformat())}"
                if resume_at is not None
                else f"will try again in {_minutes(wait)}"
            )
            body = f"{self._row.name} hit its usage limit and {when}."
        else:
            body = None
        async with self._host.cache.transaction():
            await self._host.keep_claim()
            await self._host.cache.delete_agent_turn(turn.id)
            if body is not None:
                await self._send([batch.last.from_prefix], body, batch, reply_to=None)
        await self._set_state("limited", resume_at=resume_at)

    async def _wait_out_limit(self) -> None:
        wait, self._limit_wait_s = self._limit_wait_s, None
        if wait is None:
            return
        await asyncio.sleep(wait)
        await self._set_state("idle")

    async def _ack(self, rows: tuple[StoredChatMessage, ...]) -> None:
        for row in rows:
            await messaging.ack(self._host.cache, prefix=self._prefix, message_id=row.id)

    def _crashed_too_often(self) -> bool:
        now = time.monotonic()
        self._crashes.append(now)
        while self._crashes and now - self._crashes[0] > CRASH_WINDOW_S:
            self._crashes.popleft()
        return len(self._crashes) >= CRASH_LIMIT

    async def _reply(self, body: str, batch: Batch) -> messaging.SentPost | None:
        """The answer, to whoever it serves (see Batch.answers) and the agents it @-tags in a group.

        A tagged agent's copy is its own post when it waits for approval and the answer does
        not; the post to the writer comes first and is the one returned.
        """
        cache = self._host.cache
        last = batch.answers
        to = [last.from_prefix, *await self._tagged(batch, body, besides=last.from_prefix)]
        by_hold: dict[str | None, list[str]] = {}
        for prefix in to:
            hold = await chat_routing.hold_for(
                cache, batch.chat, sender=self._prefix, recipient=prefix, hop=_reply_hop(batch)
            )
            by_hold.setdefault(hold, []).append(prefix)
        first = None
        for recipients in by_hold.values():
            try:
                sent = await self._post(recipients, body, batch, reply_to=last.id)
            except NotesMCPError as e:
                await self._not_sent(batch, e, recipients)
                continue
            first = first or sent
        return first

    async def _not_sent(self, batch: Batch, error: NotesMCPError, missed: list[str]) -> None:
        """Tell the writer that the answer, or a tagged agent's copy of it, did not go, and why.

        The turn itself still counts. A notice that cannot be stored either is only logged.
        """
        logger.warning(
            "agent_reply_not_sent",
            extra={"agent_id": self.agent_id, "missed": missed, "error": str(error)},
        )
        if isinstance(error, DuplicateAskError):
            return  # The same answer went already (a restarted turn).
        writer = batch.answers.from_prefix
        if writer in missed:
            body = NOT_SENT.format(name=self._row.name, why=_why_not_sent(error, to="you"))
        else:
            names = await self._names(missed)
            to = ", ".join(names[p] for p in missed)
            body = NOT_REACHED.format(name=self._row.name, to=to, why=_why_not_sent(error, to=to))
        try:
            await messaging.post_notice(
                self._host.cache,
                self._host.publish,
                chat_id=batch.chat.id,
                to_prefix=writer,
                body=body,
                reply_to=batch.answers.id,
            )
        except NotesMCPError as e:
            logger.warning(
                "agent_not_sent_notice_failed", extra={"agent_id": self.agent_id, "error": str(e)}
            )

    async def _tagged(self, batch: Batch, body: str, *, besides: str) -> list[str]:
        """The group's other agents ``body`` tags by name (all of them for @all)."""
        if batch.chat.kind != "group":
            return []
        others = [
            m.prefix for m in await self._host.cache.list_chat_members(batch.chat.id)
            if m.prefix not in (self._prefix, besides)
        ]  # fmt: skip
        names = await self._names(others)
        mentions = chat_routing.parse_mentions(body, names)
        if mentions == "all":
            return others
        return [p for p in others if isinstance(mentions, list) and p in mentions]

    async def _post(
        self, to: list[str], body: str, batch: Batch, *, reply_to: str | None
    ) -> messaging.SentPost:
        return await messaging.send_post(
            self._host.cache,
            self._host.wake,
            from_prefix=self._prefix,
            to_prefixes=to,
            body=body,
            reply_to=reply_to,
            chat_id=batch.chat.id,
            publish_event=self._host.publish,
        )

    async def _send(
        self, to: list[str], body: str, batch: Batch, *, reply_to: str | None
    ) -> messaging.SentPost | None:
        """A notice from this agent (could not answer, usage limit); one that fails is logged."""
        try:
            return await self._post(to, body, batch, reply_to=reply_to)
        except NotesMCPError as e:
            # The sender may have been deleted or revoked since; the turn itself still counts.
            logger.warning(
                "agent_reply_not_sent", extra={"agent_id": self.agent_id, "error": str(e)}
            )
            return None

    async def _count_reply(self, chat: StoredChat) -> None:
        """Count a delivered reply between agents in an Auto chat; pause the chat at the limit."""
        cache = self._host.cache
        if chat.mode != "auto" or chat.kind == "direct":
            return
        if await cache.count_chat_reply(chat.id) >= self._host.pair_limit:
            await cache.update_chat(chat.id, paused_at=datetime.now(UTC).isoformat())
            event = {"type": "agent_chat", "chat": chat.id, "change": "status"}
            await cache.defer_until_commit(lambda: self._host.publish(event))


def _member_line(
    name: str, agent: StoredManagedAgent | None, card: str | None, limit: str | None
) -> str:
    """A peer as another agent reads it: what runs it and the job the person gave it, else what
    it says it does (quoted: its own words), and whether it waits out a usage limit."""
    about = [runtime_registry.label(agent.runtime)] if agent is not None else []
    if agent is not None and agent.role:
        about.append(f"role: {agent.role}")
    elif card:
        about.append(f"says it: {json.dumps(card, ensure_ascii=False)}")
    if limit:
        about.append(limit)
    return f"{name} ({'; '.join(about)})" if about else name


def _newest_within(lines: list[str], max_bytes: int) -> list[str]:
    """The newest of ``lines`` (oldest first) that fit in ``max_bytes``, still oldest first; the
    newest alone is cut to fit when it is too long."""
    kept: list[str] = []
    room = max_bytes
    for line in reversed(lines):
        size = len(line.encode("utf-8")) + 1
        if size > room:
            if not kept:
                kept.append(_cut_to(line, room - 1))
            break
        kept.append(line)
        room -= size
    return kept[::-1]


def _why_not_sent(error: NotesMCPError, *, to: str) -> str:
    """Why an answer to ``to`` did not go, in a sentence for the person."""
    text = str(error)
    why = next((w for code, w in _NOT_SENT_WHY.items() if code in text), None)
    return why.format(to=to) if why is not None else text.rstrip(".")


def _reply_hop(batch: Batch) -> int:
    """The hop of this agent's answer to ``batch``."""
    return chat_routing.hop_after(batch.answers, sender_is_owner=False)


def _minutes(seconds: float) -> str:
    n = max(1, round(seconds / 60))
    return "1 minute" if n == 1 else f"{n} minutes"


def _cut_to(text: str, size: int) -> str:
    """``text`` cut to ``size`` UTF-8 bytes, ending in an ellipsis."""
    room = max(size - len("…".encode()), 0)
    return text.encode("utf-8")[:room].decode("utf-8", errors="ignore") + "…"


def _retention_cutoff() -> str:
    return (datetime.now(UTC) - messaging.ACKED_MESSAGE_RETENTION).isoformat()


__all__ = [
    "ADMISSION_DELAY_S",
    "CONTEXT_HEAD",
    "DEFAULT_PAIR_LIMIT",
    "INTERRUPTED",
    "NOT_SENT",
    "NO_REPLY",
    "RESTARTED_MID_TURN",
    "RESUMED_NOTE",
    "STOPPED_BY_YOU",
    "STOPPED_MID_TURN",
    "TOKEN_KEY",
    "TOKEN_SOURCE_PREFIX",
    "AgentHost",
    "Batch",
    "ManagedAgent",
    "fit_reply",
    "token_source",
]
