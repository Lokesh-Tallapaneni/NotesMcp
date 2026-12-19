"""Who may read agent chats, and how a chat, its members and each post's author are named."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from notesmcp.agents import chat_routing, messaging
from notesmcp.core.clock import utc_now
from notesmcp.core.errors import NotFoundError
from notesmcp.security.scope import current_actor, has_scope, is_agent
from notesmcp.services.agent_sessions import STATE_TEXT, waiting_text

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from notesmcp.cache import StoredChat, StoredManagedAgent, StoredPost
    from notesmcp.cache.unified import UnifiedCache

YOU: Final = "You"
# An agent whose key was revoked (deleted here, or removed in Settings) or has expired.
REMOVED: Final = "removed"
REMOVED_TEXT: Final = "Removed"
NOTICE_AUTHOR: Final = "NotesMCP"


@dataclass(frozen=True, slots=True)
class MemberView:
    """An agent in a chat; ``state`` is its managed state (None for an agent run elsewhere)."""

    prefix: str
    name: str
    agent_id: str | None
    state: str | None
    state_text: str | None
    # The folder a managed agent works in; None for an agent run elsewhere.
    workdir: str | None
    # What an idle managed agent waits for ("Waiting for Coder"); also its state_text then.
    waiting_for: str | None = None
    # When it entered its state (a slow start counts from it); when a usage limit ends.
    state_since: str | None = None
    resume_at: str | None = None
    # What the person said a managed agent does ("Writes and runs tests").
    role: str | None = None
    # What the agent says it does, in its own words, when it registered.
    about: str | None = None


class Agents:
    """Names, managed rows and owner checks, looked up once per answer."""

    def __init__(
        self,
        cache: UnifiedCache,
        managed: Iterable[StoredManagedAgent],
        dead: set[str],
        waiting: dict[str, str],
        cards: dict[str, str],
    ) -> None:
        self._cache = cache
        self.managed = {m.key_prefix: m for m in managed}
        self._dead = dead
        self._waiting = waiting
        self._cards = cards
        self._owner: dict[str, bool] = {}

    @classmethod
    async def load(cls, cache: UnifiedCache) -> Agents:
        managed = await cache.agents.list_managed_agents()
        waiting = {}
        now = utc_now()
        for row in managed:
            idle = row.state == "idle"
            text = await waiting_text(cache, row.key_prefix, now=now) if idle else None
            if text is not None:
                waiting[row.key_prefix] = text
        dead = await messaging.dead_key_prefixes(cache)
        return cls(cache, managed, dead, waiting, await cache.agents.list_agent_cards())

    async def learn_owners(self, prefixes: Iterable[str]) -> None:
        """Find out in one read which of ``prefixes`` are the owner, for :meth:`is_owner`."""
        unknown = [p for p in dict.fromkeys(prefixes) if p not in self._owner]
        if unknown:
            owners = await chat_routing.owners_among(self._cache, unknown)
            self._owner.update({p: p in owners for p in unknown})

    async def is_owner(self, prefix: str) -> bool:
        if prefix not in self._owner:
            self._owner[prefix] = await chat_routing.is_owner(self._cache, prefix)
        return self._owner[prefix]

    def member(self, prefix: str, name: str) -> MemberView:
        row = self.managed.get(prefix)
        if row is None and prefix in self._dead:
            return MemberView(prefix, name, None, REMOVED, REMOVED_TEXT, None)
        state = row.state if row is not None else None
        return MemberView(
            prefix=prefix,
            name=row.name if row is not None else name,
            agent_id=row.id if row is not None else None,
            state=state,
            state_text=self._waiting.get(prefix)
            or (STATE_TEXT.get(state) if state is not None else None),
            workdir=row.workdir if row is not None else None,
            waiting_for=self._waiting.get(prefix),
            state_since=row.state_since if row is not None else None,
            resume_at=row.resume_at if row is not None and state == "limited" else None,
            role=row.role if row is not None else None,
            about=self._cards.get(prefix),
        )


def chat_title(chat: StoredChat, members: Sequence[MemberView]) -> str:
    if chat.kind != "pair" and chat.name:
        return chat.name
    return " and ".join(m.name for m in members) or chat.id


async def author(agents: Agents, post: StoredPost, names: dict[str, str]) -> str:
    if post.notice:
        return NOTICE_AUTHOR
    if await agents.is_owner(post.from_prefix):
        return YOU
    return agents.member(post.from_prefix, names.get(post.from_prefix, post.from_prefix)).name


def sees_agent_chats() -> bool:
    """Whether the caller may see agent chats: this computer, or an unfenced person admin key."""
    actor = current_actor()
    if actor is None:
        return True
    return not is_agent(actor) and actor.fence is None and has_scope("admin")


def require_sees_chats() -> None:
    """A key fenced to some projects reads no agent chats; to it they do not exist."""
    if not sees_agent_chats():
        raise NotFoundError("agent chats are not available to this key")


__all__ = [
    "NOTICE_AUTHOR",
    "REMOVED",
    "YOU",
    "Agents",
    "MemberView",
    "author",
    "chat_title",
    "require_sees_chats",
    "sees_agent_chats",
]
