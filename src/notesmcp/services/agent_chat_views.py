"""What the person reads of agent chats: the chat list, one chat's posts, statuses and progress."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.wikilinks import extract_wikilink_titles, normalize_title
from notesmcp.security.scope import current_actor, has_scope, is_agent
from notesmcp.services.agent_chats import (
    DIRECT_PREFIX,
    StatusView,
    member_names,
    message_status,
    unstarted_direct_agent,
)
from notesmcp.services.agent_sessions import STATE_TEXT, waiting_text
from notesmcp.services.markdown import render_markdown

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.cache import (
        ReplyTurn,
        StoredChat,
        StoredChatMessage,
        StoredManagedAgent,
        StoredPost,
        StoredTurn,
    )
    from notesmcp.cache.unified import UnifiedCache

POSTS_PAGE: Final = 50
# A view opened at a search hit holds every post from the hit to the newest, up to this many.
REVEAL_MAX = 2000
REVEAL_CONTEXT: Final = 10
MAX_CHATS: Final = 500
PREVIEW_CHARS: Final = 120
# Search: the shortest text worth a scan, how many posts one search lists, a snippet's length.
SEARCH_MIN: Final = 2
SEARCH_LIMIT: Final = 30
FIRST_CONVERSATION: Final = "First conversation"
NEW_CONVERSATION: Final = "New conversation"
SNIPPET_CHARS: Final = 160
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


@dataclass(frozen=True, slots=True)
class RecipientView:
    message_id: str
    prefix: str
    name: str
    status: str
    reason: str | None


@dataclass(frozen=True, slots=True)
class PostView:
    """One bubble: a post and, for each agent it went to, where that agent is with it."""

    id: str
    chat_id: str
    author: str
    author_prefix: str
    mine: bool
    body: str
    # The body as safe HTML (markdown rendered, raw HTML escaped), as a note's rendered_body.
    rendered_body: str
    created_at: str
    reply_to: str | None
    mentions: list[str]
    mentions_all: bool
    held: str | None
    edited_by: str | None
    notice: bool
    recipients: list[RecipientView]
    # Steps the turn behind an agent's answer took (0 for anything else); read with post_steps.
    steps: int = 0
    # The agent wrote this answer on its second try, after its session was restarted.
    after_restart: bool = False
    # How long the turn that wrote this answer took, in whole seconds; None for anything else.
    took_s: int | None = None
    # Held because agents kept answering each other (chat_routing.MAX_HOPS), not by chat mode.
    hop_limit: bool = False
    # The person stopped this answer part way; the body is what the agent wrote by then.
    stopped: bool = False


@dataclass(frozen=True, slots=True)
class UnreadAnswer:
    """The newest message for the person they have not opened: what a phone alert names."""

    id: str
    at: str
    author: str
    preview: str


@dataclass(frozen=True, slots=True)
class ChatAsking:
    """An agent in the chat waiting for the person's Allow or Deny on a tool call."""

    # Answered at /agent-chats/{chat}/asks/{id}, so a phone can answer from its notification.
    id: str
    author: str
    label: str
    at: str


@dataclass(frozen=True, slots=True)
class ChatSummary:
    """A row of the chat list, and the header of an open chat."""

    id: str
    kind: str
    title: str
    mode: str
    paused: bool
    archived: bool
    members: list[MemberView]
    last_activity_at: str | None
    preview: str | None
    preview_author: str | None
    waiting: int
    # A message for the person they have not opened yet: a bold row with a dot, never a count.
    unread: bool = False
    # That message itself, which the chat's latest post (the preview) may not be.
    unread_answer: UnreadAnswer | None = None
    # Paused by the person rather than by the reply limit.
    paused_by_you: bool = False
    # A tool call waiting for the person's Allow or Deny, which needs them like a held message.
    asking: ChatAsking | None = None
    # The group this conversation belongs to; None for a chat with one agent or two agents.
    group_id: str | None = None


@dataclass(frozen=True, slots=True)
class HeldView:
    """An agent's message waiting for the person, in the Waiting for you queue."""

    message_id: str
    chat_id: str
    chat_title: str
    author: str
    to: str
    body: str
    created_at: str
    # Held because agents kept answering each other, not by the chat's mode.
    hop_limit: bool = False


@dataclass(frozen=True, slots=True)
class ChatList:
    """Chats with an agent that is running or seen this week, then the rest (Older chats)."""

    recent: list[ChatSummary]
    older: list[ChatSummary]
    # Archived chats, newest activity first: listed apart, restored by hand.
    archived: list[ChatSummary] = field(default_factory=list)
    # Every agent message waiting for the person, oldest first, across chats.
    held: list[HeldView] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ChatView:
    """An open chat: posts oldest first, the person's queued messages, waiting ids, progress."""

    chat: ChatSummary
    posts: list[PostView]
    queued: list[PostView]
    held: list[str]
    progress: list[dict[str, object]]
    next_cursor: str | None


class _Agents:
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
    async def load(cls, cache: UnifiedCache) -> _Agents:
        managed = await cache.list_managed_agents()
        waiting = {}
        for row in managed:
            text = await waiting_text(cache, row.key_prefix) if row.state == "idle" else None
            if text is not None:
                waiting[row.key_prefix] = text
        dead = await messaging.dead_key_prefixes(cache)
        return cls(cache, managed, dead, waiting, await cache.list_agent_cards())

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


def _title(chat: StoredChat, members: Sequence[MemberView]) -> str:
    if chat.kind != "pair" and chat.name:
        return chat.name
    return " and ".join(m.name for m in members) or chat.id


def _preview(body: str) -> str:
    line = body.strip().splitlines()[0] if body.strip() else ""
    return line if len(line) <= PREVIEW_CHARS else line[: PREVIEW_CHARS - 1] + "…"


async def _summary(
    cache: UnifiedCache,
    agents: _Agents,
    chat: StoredChat,
    waiting: int,
    unread: StoredChatMessage | None = None,
    sup: Supervisor | None = None,
) -> ChatSummary:
    names = await member_names(cache, chat.id)
    members = [agents.member(prefix, name) for prefix, name in names.items()]
    last = await cache.list_chat_posts(chat.id, before=None, limit=1)
    author = None
    if last:
        author = await _author(agents, last[0], names)
    return ChatSummary(
        id=chat.id,
        kind=chat.kind,
        title=_title(chat, members),
        mode=chat.mode,
        paused=chat.paused_at is not None,
        paused_by_you=chat.paused_at is not None and await cache.is_chat_paused_by_you(chat.id),
        archived=chat.archived_at is not None,
        members=members,
        last_activity_at=chat.last_activity_at,
        preview=_preview(last[0].body) if last else None,
        preview_author=author,
        waiting=waiting,
        unread=unread is not None,
        unread_answer=await _unread_answer(agents, unread, names) if unread else None,
        asking=_asking(sup, chat.id, members),
        group_id=await cache.get_chat_group(chat.id) if chat.kind == "group" else None,
    )


def _asking(sup: Supervisor | None, chat_id: str, members: list[MemberView]) -> ChatAsking | None:
    """The first member's tool call in this chat that waits for the person, if any."""
    if sup is None:
        return None
    for member in members:
        view = sup.current_progress(member.agent_id, chat_id) if member.agent_id else None
        if view is not None and view.chat_id == chat_id and view.asking:
            asking = view.asking
            return ChatAsking(asking["id"], member.name, asking["label"], asking["at"])
    return None


async def _unread_answer(
    agents: _Agents, row: StoredChatMessage, names: dict[str, str]
) -> UnreadAnswer:
    if row.notice:
        author = NOTICE_AUTHOR
    else:
        author = agents.member(row.from_prefix, names.get(row.from_prefix, row.from_prefix)).name
    return UnreadAnswer(id=row.id, at=row.created_at, author=author, preview=_preview(row.body))


async def _author(agents: _Agents, post: StoredPost, names: dict[str, str]) -> str:
    if post.notice:
        return NOTICE_AUTHOR
    if await agents.is_owner(post.from_prefix):
        return YOU
    return agents.member(post.from_prefix, names.get(post.from_prefix, post.from_prefix)).name


def _held_counts(rows: Iterable[StoredChatMessage]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.chat_id] = counts.get(row.chat_id, 0) + 1
    return counts


def _unstarted_direct(prefix: str, name: str, agents: _Agents) -> ChatSummary:
    """An agent's direct chat before anything was said in it."""
    member = agents.member(prefix, name)
    return ChatSummary(
        id=f"{DIRECT_PREFIX}{prefix}",
        kind="direct",
        title=member.name,
        mode="auto",
        paused=False,
        archived=False,
        members=[member],
        last_activity_at=None,
        preview=None,
        preview_author=None,
        waiting=0,
    )


def _require_sees_chats() -> None:
    """A key fenced to some projects reads no agent chats; to it they do not exist."""
    if not sees_agent_chats():
        raise NotFoundError("agent chats are not available to this key")


async def list_archived(cache: UnifiedCache) -> list[ChatSummary]:
    """Archived chats, newest activity first."""
    _require_sees_chats()
    return await _archived(cache, await _Agents.load(cache))


async def _archived(cache: UnifiedCache, agents: _Agents) -> list[ChatSummary]:
    if not await cache.count_archived_chats():
        return []
    chats = await cache.list_chats(before=None, limit=MAX_CHATS, include_archived=True)
    return [await _summary(cache, agents, c, 0) for c in chats if c.archived_at is not None]


async def list_chats(cache: UnifiedCache, sup: Supervisor | None = None) -> ChatList:
    """Every chat, newest activity first; agents with no messages yet have their direct chat."""
    _require_sees_chats()
    agents = await _Agents.load(cache)
    active: dict[str, str] = {m.key_prefix: m.name for m in agents.managed.values()}
    for agent in await messaging.list_agents(cache):
        active.setdefault(agent.prefix, agent.display_name)
    active = {p: n for p, n in active.items() if not await agents.is_owner(p)}
    held_rows = await cache.list_held(None)
    waiting = _held_counts(held_rows)
    recent: list[ChatSummary] = []
    older: list[ChatSummary] = []
    started: set[str] = set()
    unread = await cache.get_newest_unread_by_chat(chat_routing.LOOPBACK_PREFIX)
    for chat in await cache.list_chats(before=None, limit=MAX_CHATS, include_archived=False):
        summary = await _summary(
            cache, agents, chat, waiting.get(chat.id, 0), unread.get(chat.id), sup
        )
        started.add(chat.id)
        is_recent = any(m.prefix in active for m in summary.members)
        (recent if is_recent else older).append(summary)
    archived = await _archived(cache, agents)
    # An archived direct chat is started too: it must not come back as an empty one.
    started.update(c.id for c in archived)
    for prefix, name in active.items():
        if f"{DIRECT_PREFIX}{prefix}" not in started:
            recent.append(_unstarted_direct(prefix, name, agents))
    titles = {c.id: c.title for c in [*recent, *older, *archived]}
    held = await _held_queue(cache, held_rows, titles)
    return ChatList(recent=recent, older=older, archived=archived, held=held)


async def managed_members(cache: UnifiedCache) -> list[MemberView]:
    """Each agent this server runs, as it shows in a chat's member list, by name."""
    agents = await _Agents.load(cache)
    rows = sorted(agents.managed.values(), key=lambda r: r.name.casefold())
    return [agents.member(r.key_prefix, r.name) for r in rows]


def _over_hop_limit(held: str | None, hop: int) -> bool:
    return held == "approval" and hop > chat_routing.MAX_HOPS


async def _held_queue(
    cache: UnifiedCache, rows: Sequence[StoredChatMessage], titles: dict[str, str]
) -> list[HeldView]:
    prefixes = list({p for r in rows for p in (r.from_prefix, r.to_prefix)})
    names = await cache.list_agent_names(prefixes)
    return [
        HeldView(
            message_id=r.id,
            chat_id=r.chat_id,
            chat_title=titles.get(r.chat_id, r.chat_id),
            author=names.get(r.from_prefix, r.from_prefix),
            to=names.get(r.to_prefix, r.to_prefix),
            body=r.body,
            created_at=r.created_at,
            hop_limit=_over_hop_limit(r.held, r.hop),
        )
        for r in rows
    ]


async def _unstarted_summary(cache: UnifiedCache, chat_id: str) -> ChatSummary:
    prefix = await unstarted_direct_agent(cache, chat_id)
    if prefix is None:
        raise NotFoundError(f"conversation not found: {chat_id}")
    agent = await cache.get_agent(prefix)
    name = str(agent["display_name"]) if agent else prefix
    return _unstarted_direct(prefix, name, await _Agents.load(cache))


async def get_chat_summary(cache: UnifiedCache, chat_id: str) -> ChatSummary:
    """A chat's list row, including an agent's direct chat before its first message."""
    _require_sees_chats()
    chat = await cache.get_chat(chat_id)
    if chat is None:
        return await _unstarted_summary(cache, chat_id)
    agents = await _Agents.load(cache)
    return await _summary(cache, agents, chat, len(await cache.list_held(chat_id)))


class _PostReader:
    """Turns stored posts into bubbles with statuses, for one chat."""

    def __init__(
        self,
        chat: StoredChat,
        agents: _Agents,
        names: dict[str, str],
        last_post: dict[str, int],
        paused_by_you: bool = False,
    ) -> None:
        self.chat = chat
        self.agents = agents
        self.names = names
        self.last_post = last_post
        self.paused_by_you = paused_by_you

    @classmethod
    async def load(cls, cache: UnifiedCache, chat: StoredChat) -> _PostReader:
        return cls(
            chat,
            await _Agents.load(cache),
            await member_names(cache, chat.id),
            await cache.get_last_post_seqs(chat.id),
            chat.paused_at is not None and await cache.is_chat_paused_by_you(chat.id),
        )

    async def read(self, cache: UnifiedCache, posts: Sequence[StoredPost]) -> list[PostView]:
        ids = [m.id for p in posts for m in p.messages]
        turns = await cache.get_latest_turns(ids)
        replies = await cache.get_reply_turns([p.post_id for p in posts])
        links = await _wikilinks(cache, posts)
        return [await self._post(post, turns, replies.get(post.post_id), links) for post in posts]

    async def _post(
        self,
        post: StoredPost,
        turns: dict[str, StoredTurn],
        reply: ReplyTurn | None,
        links: dict[str, list[str]],
    ) -> PostView:
        mentions = post.mentions
        recipients = [] if post.notice else await self._recipients(post, turns)
        return PostView(
            id=post.post_id,
            chat_id=post.chat_id,
            author=await _author(self.agents, post, self.names),
            author_prefix=post.from_prefix,
            mine=not post.notice and await self.agents.is_owner(post.from_prefix),
            body=post.body,
            rendered_body=render_markdown(post.body, links, create_missing=False),
            created_at=post.created_at,
            reply_to=post.reply_to,
            mentions=list(mentions) if isinstance(mentions, list) else [],
            mentions_all=mentions == "all",
            held=post.held,
            edited_by=post.edited_by,
            notice=post.notice,
            recipients=recipients,
            steps=reply.steps if reply is not None else 0,
            after_restart=reply is not None and reply.attempt >= 2,
            took_s=reply.took_s if reply is not None else None,
            hop_limit=_over_hop_limit(post.held, post.hop),
            stopped=reply is not None and reply.error == STOPPED_BY_YOU,
        )

    async def _recipients(
        self, post: StoredPost, turns: dict[str, StoredTurn]
    ) -> list[RecipientView]:
        out: list[RecipientView] = []
        for row in post.messages:
            if await self.agents.is_owner(row.to_prefix):
                continue
            status = self._status(row, turns)
            member = self.agents.member(row.to_prefix, self.names.get(row.to_prefix, row.to_prefix))
            out.append(
                RecipientView(row.id, row.to_prefix, member.name, status.kind, status.reason)
            )
        return out

    def _status(self, row: StoredChatMessage, turns: dict[str, StoredTurn]) -> StatusView:
        managed = self.agents.managed.get(row.to_prefix)
        return message_status(
            row,
            turn=turns.get(row.id),
            agent_state=managed.state if managed is not None else None,
            chat_paused=self.chat.paused_at is not None,
            replied=self.last_post.get(row.to_prefix, 0) > row.seq,
            paused_by_you=self.paused_by_you,
        )


def _is_queued(post: PostView) -> bool:
    return (
        post.mine and bool(post.recipients) and all(r.status == "queued" for r in post.recipients)
    )


async def _wikilinks(cache: UnifiedCache, posts: Sequence[StoredPost]) -> dict[str, list[str]]:
    """``[[Title]]`` in a page of posts, by normalized title, to the ids of items titled so."""
    titles = list({t: None for p in posts for t in extract_wikilink_titles(p.body)})
    found = await cache.find_item_ids_by_title(titles)
    return {normalize_title(t): found.get(t.casefold(), []) for t in titles}


async def chat_view(
    cache: UnifiedCache,
    sup: Supervisor | None,
    chat_id: str,
    *,
    before: str | None = None,
    through: str | None = None,
    limit: int = POSTS_PAGE,
) -> ChatView:
    """One chat a page at a time, newest page first; ``before`` is the oldest post id shown.

    ``through`` (a search hit) instead shows every post from that one to the newest, with a few
    before it for context, so the hit can be shown however far back it is.
    """
    _require_sees_chats()
    chat = await cache.get_chat(chat_id)
    if chat is None:
        summary = await _unstarted_summary(cache, chat_id)
        return ChatView(summary, [], [], [], _progress(sup, summary), None)
    agents = await _Agents.load(cache)
    newest = None
    if before is None:
        newest = (await cache.get_newest_unread_by_chat(chat_routing.LOOPBACK_PREFIX)).get(chat_id)
    summary = await _summary(cache, agents, chat, len(await cache.list_held(chat_id)), newest, sup)
    if through is not None:
        page, cursor = await _posts_through(cache, chat_id, through)
    else:
        page = await cache.list_chat_posts(chat_id, before=before, limit=limit + 1)
        more = len(page) > limit
        page = page[1:] if more else page
        cursor = page[0].post_id if more and page else None
    reader = await _PostReader.load(cache, chat)
    views = await reader.read(cache, page)
    queued = [p for p in views if _is_queued(p)]
    return ChatView(
        chat=summary,
        posts=[p for p in views if not _is_queued(p)],
        queued=queued if before is None else [],
        held=[row.id for row in await cache.list_held(chat_id)],
        progress=_progress(sup, summary),
        next_cursor=cursor,
    )


async def _posts_through(
    cache: UnifiedCache, chat_id: str, post_id: str
) -> tuple[list[StoredPost], str | None]:
    """The chat's posts from ``REVEAL_CONTEXT`` before ``post_id`` to the newest, and the cursor
    for the ones before those."""
    post = await cache.get_post(post_id)
    if post is None or post.chat_id != chat_id:
        raise NotFoundError("That message is no longer in the conversation.")
    page = await cache.list_chat_posts(chat_id, before=None, limit=REVEAL_MAX + REVEAL_CONTEXT + 1)
    at = next((n for n, p in enumerate(page) if p.post_id == post_id), None)
    if at is None or len(page) - at - 1 > REVEAL_MAX:
        raise ValidationError(
            field="through",
            reason=f"That message is more than {REVEAL_MAX} messages back; scroll up to it.",
        )
    page = page[max(0, at - REVEAL_CONTEXT) :]
    older = await cache.count_chat_posts(chat_id, before=page[0].post_id)
    return page, page[0].post_id if older else None


def _progress(sup: Supervisor | None, chat: ChatSummary) -> list[dict[str, object]]:
    """What each member is writing in this chat right now, so a page opened mid-turn catches up."""
    if sup is None:
        return []
    found: list[dict[str, object]] = []
    for member in chat.members:
        view = sup.current_progress(member.agent_id, chat.id) if member.agent_id else None
        if view is not None:
            found.append(asdict(view))
    return found


async def read_post(cache: UnifiedCache, post_id: str) -> PostView:
    """The bubble of one post, such as the one just written."""
    _require_sees_chats()
    post = await cache.get_post(post_id)
    if post is None:
        raise NotFoundError(f"post not found: {post_id}")
    chat = await cache.get_chat(post.chat_id)
    if chat is None:
        raise NotFoundError(f"conversation not found: {post.chat_id}")
    reader = await _PostReader.load(cache, chat)
    return (await reader.read(cache, [post]))[0]


async def post_steps(cache: UnifiedCache, post_id: str) -> list[dict[str, str]]:
    """The steps an agent took to write one answer, as its turn stored them."""
    _require_sees_chats()
    if await cache.get_post(post_id) is None:
        raise NotFoundError(f"post not found: {post_id}")
    return await cache.get_reply_steps(post_id)


def sees_agent_chats() -> bool:
    """Whether the caller may see agent chats: this computer, or an unfenced person admin key."""
    actor = current_actor()
    if actor is None:
        return True
    return not is_agent(actor) and actor.fence is None and has_scope("admin")


async def count_waiting(cache: UnifiedCache, sup: Supervisor | None = None) -> int:
    """The Agents badge: agents' messages waiting for the person's approval, and tool calls
    waiting for their Allow or Deny."""
    if not sees_agent_chats():
        return 0
    return await cache.count_held() + (sup.count_asks() if sup is not None else 0)


@dataclass(frozen=True, slots=True)
class SearchHit:
    """A post that contains the searched text, with enough to list it and open it."""

    chat_id: str
    chat_title: str
    archived: bool
    post_id: str
    author: str
    created_at: str
    # The post on one line, cut around the first match.
    snippet: str


_ONE_AGENT_KINDS: Final = ("direct", "pair")


class ChatRef(Protocol):
    """What naming a conversation needs of a chat: its id and kind."""

    @property
    def id(self) -> str: ...

    @property
    def kind(self) -> str: ...


WITHIN_HELP: Final = "within is agents, groups, agent:<id> or group:<id>"


async def _scope(cache: UnifiedCache, within: str | None) -> dict[str, Any]:
    """The search filters for a tab ("agents", "groups") or a page ("agent:<id>", "group:<id>")."""
    if within is None:
        return {}
    if within == "agents":
        return {"kinds": _ONE_AGENT_KINDS}
    if within == "groups":
        return {"kinds": ("group",)}
    kind, _, ref = within.partition(":")
    if kind == "agent" and ref:
        row = await cache.get_managed_agent(ref)
        if row is None:
            raise NotFoundError(f"managed agent not found: {ref}")
        return {"kinds": _ONE_AGENT_KINDS, "member": row.key_prefix}
    if kind == "group" and ref:
        if await cache.get_agent_group(ref) is None:
            raise NotFoundError(f"agent group not found: {ref}")
        return {"group_id": ref}
    raise ValidationError(field="within", reason=WITHIN_HELP)


def conversation_title(chat: ChatRef, title: str, *, owner: str, untitled: str) -> str:
    """A conversation's name in its agent's or group's list.

    ``owner`` is the agent's or group's name and ``untitled`` what a chat without a name reads as
    (its members). The chat a group or an agent had before conversations existed is "First
    conversation"; a new one keeps "New conversation" until its first message names it.
    """
    if chat.kind == "pair":
        return title
    # A group's first chat carries the group's name; a later direct one has its own id part.
    later_direct = chat.kind == "direct" and chat.id.count(":") > 1
    if title == owner and not later_direct:
        return FIRST_CONVERSATION
    return NEW_CONVERSATION if title in (owner, untitled) else title


async def _hit_title(
    cache: UnifiedCache, chat: StoredChat, members: Sequence[MemberView], title: str
) -> str:
    """ "Planner · Release notes": the agent or group, then the conversation."""
    untitled = " and ".join(m.name for m in members) or chat.id
    group_id = await cache.get_chat_group(chat.id)
    if group_id is not None:
        group = await cache.get_agent_group(group_id)
        owner = group.name if group is not None else untitled
    elif chat.kind == "direct" and len(members) == 1:
        owner = members[0].name
    else:
        return title
    return f"{owner} · {conversation_title(chat, title, owner=owner, untitled=untitled)}"


async def search_posts(
    cache: UnifiedCache, text: str, *, chat_id: str | None = None, within: str | None = None
) -> list[SearchHit]:
    """Posts that contain ``text``, newest first: in every chat, in ``chat_id``, or ``within``
    one tab or one agent's or group's conversations."""
    _require_sees_chats()
    text = " ".join(text.split())
    if len(text) < SEARCH_MIN:
        raise ValidationError(field="q", reason=f"Type at least {SEARCH_MIN} characters.")
    scope = await _scope(cache, within)
    posts = await cache.search_chat_posts(text, chat_id=chat_id, limit=SEARCH_LIMIT, **scope)
    agents = await _Agents.load(cache)
    chats: dict[str, tuple[StoredChat, dict[str, str], str]] = {}
    hits: list[SearchHit] = []
    for post in posts:
        if post.chat_id not in chats:
            chat = await cache.get_chat(post.chat_id)
            if chat is None:
                continue
            names = await member_names(cache, chat.id)
            members = [agents.member(prefix, name) for prefix, name in names.items()]
            title = await _hit_title(cache, chat, members, _title(chat, members))
            chats[post.chat_id] = (chat, names, title)
        chat, names, title = chats[post.chat_id]
        hits.append(
            SearchHit(
                chat_id=chat.id,
                chat_title=title,
                archived=chat.archived_at is not None,
                post_id=post.post_id,
                author=await _author(agents, post, names),
                created_at=post.created_at,
                snippet=_snippet(post.body, text),
            )
        )
    return hits


def _snippet(body: str, text: str) -> str:
    line = " ".join(body.split())
    if len(line) <= SNIPPET_CHARS:
        return line
    at = max(line.lower().find(text.lower()), 0)
    start = max(0, at - (SNIPPET_CHARS - len(text)) // 2)
    end = min(len(line), start + SNIPPET_CHARS)
    start = max(0, end - SNIPPET_CHARS)
    return ("…" if start else "") + line[start:end].strip() + ("…" if end < len(line) else "")


__all__ = [
    "ChatList",
    "ChatSummary",
    "ChatView",
    "MemberView",
    "PostView",
    "RecipientView",
    "SearchHit",
    "chat_view",
    "count_waiting",
    "get_chat_summary",
    "list_archived",
    "list_chats",
    "read_post",
    "search_posts",
    "sees_agent_chats",
]
