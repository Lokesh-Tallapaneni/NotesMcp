"""What the person reads of agent chats: the chat list, one chat's posts, statuses and progress."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Final

from notesmcp.agent_sessions.managed import STOPPED_BY_YOU
from notesmcp.agents import chat_routing, messaging
from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.core.plain_text import first_plain_line
from notesmcp.core.wikilinks import extract_wikilink_titles, normalize_title
from notesmcp.services._agent_reads import (
    DIRECT_PREFIX,
    member_names,
    member_names_of_chats,
    unstarted_direct_agent,
)
from notesmcp.services.agent_chat_access import (
    NOTICE_AUTHOR,
    Agents,
    MemberView,
    author,
    chat_title,
    require_sees_chats,
    sees_agent_chats,
)
from notesmcp.services.agent_chats import StatusView, message_status
from notesmcp.services.automation_run_views import RunPage, pages_of_messages
from notesmcp.services.markdown import render_markdown_off_loop
from notesmcp.services.pagination import item_cursor, read_item_cursor

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import (
        ReplyTurn,
        StoredChat,
        StoredChatMessage,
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
    # Set when this is the prompt of an automation's run, with what the agent was told beside it.
    run: RunPage | None = None


@dataclass(frozen=True, slots=True)
class ChatAutomation:
    """The automation whose runs a conversation holds."""

    id: str
    name: str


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
    # The automation that started this conversation; it is listed under its runs.
    automation: ChatAutomation | None = None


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


def _preview(body: str) -> str:
    line = first_plain_line(body)
    return line if len(line) <= PREVIEW_CHARS else line[: PREVIEW_CHARS - 1] + "…"


@dataclass(frozen=True, slots=True)
class _ChatRows:
    """What the list rows of many chats read, loaded once for all of them."""

    names: dict[str, dict[str, str]]
    last: dict[str, StoredPost]
    paused_by_you: set[str]
    groups: dict[str, str]
    automations: dict[str, tuple[str, str]]

    @classmethod
    async def load(cls, cache: UnifiedCache, chats: Sequence[StoredChat]) -> _ChatRows:
        ids = [c.id for c in chats]
        return cls(
            names=await member_names_of_chats(cache, ids),
            last=await cache.agents.get_last_posts(ids),
            paused_by_you=await cache.agents.list_chats_paused_by_you(
                [c.id for c in chats if c.paused_at is not None]
            ),
            groups=await cache.agents.get_chat_groups([c.id for c in chats if c.kind == "group"]),
            automations=await cache.automation_agents.get_automations_of_chats(ids),
        )


async def _summary(
    agents: Agents,
    chat: StoredChat,
    rows: _ChatRows,
    waiting: int,
    unread: StoredChatMessage | None = None,
    sup: Supervisor | None = None,
) -> ChatSummary:
    names = rows.names.get(chat.id, {})
    members = [agents.member(prefix, name) for prefix, name in names.items()]
    last = rows.last.get(chat.id)
    last_author = await author(agents, last, names) if last is not None else None
    started_by = rows.automations.get(chat.id)
    return ChatSummary(
        id=chat.id,
        kind=chat.kind,
        title=chat_title(chat, members),
        mode=chat.mode,
        paused=chat.paused_at is not None,
        paused_by_you=chat.id in rows.paused_by_you,
        archived=chat.archived_at is not None,
        members=members,
        last_activity_at=chat.last_activity_at,
        preview=_preview(last.body) if last is not None else None,
        preview_author=last_author,
        waiting=waiting,
        unread=unread is not None,
        unread_answer=await _unread_answer(agents, unread, names) if unread else None,
        asking=_asking(sup, chat.id, members),
        group_id=rows.groups.get(chat.id),
        automation=ChatAutomation(*started_by) if started_by else None,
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
    agents: Agents, row: StoredChatMessage, names: dict[str, str]
) -> UnreadAnswer:
    if row.notice:
        by = NOTICE_AUTHOR
    else:
        by = agents.member(row.from_prefix, names.get(row.from_prefix, row.from_prefix)).name
    return UnreadAnswer(id=row.id, at=row.created_at, author=by, preview=_preview(row.body))


def _held_counts(rows: Iterable[StoredChatMessage]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row.chat_id] = counts.get(row.chat_id, 0) + 1
    return counts


def _unstarted_direct(prefix: str, name: str, agents: Agents) -> ChatSummary:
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


async def _summaries(
    cache: UnifiedCache, agents: Agents, chats: Sequence[StoredChat], sup: Supervisor | None
) -> list[ChatSummary]:
    """List rows for ``chats`` alone, as :func:`list_chats` builds them (archived ones never wait
    or count as unread there either)."""
    if not chats:
        return []
    rows = await _ChatRows.load(cache, chats)
    await agents.learn_owners([post.from_prefix for post in rows.last.values()])
    waiting: dict[str, int] = {}
    unread: dict[str, StoredChatMessage] = {}
    if any(c.archived_at is None for c in chats):  # only open chats wait or count as unread
        open_ids = [c.id for c in chats if c.archived_at is None]
        waiting = await cache.agents.count_held_by_chat(open_ids)
        unread = await cache.agents.get_newest_unread_by_chat(chat_routing.LOOPBACK_PREFIX)
    return [
        await _summary(agents, c, rows, 0)
        if c.archived_at is not None
        else await _summary(agents, c, rows, waiting.get(c.id, 0), unread.get(c.id), sup)
        for c in chats
    ]


async def _open_and_archived(
    cache: UnifiedCache,
    agents: Agents,
    open_: Sequence[StoredChat],
    archived: Sequence[StoredChat],
    sup: Supervisor | None,
) -> tuple[list[ChatSummary], list[ChatSummary]]:
    """List rows for both in one pass, so names, held rows and unread are read once."""
    rows = await _summaries(cache, agents, [*open_, *archived], sup)
    return rows[: len(open_)], rows[len(open_) :]


async def member_conversations(
    agg: AggregatorService,
    sup: Supervisor | None,
    prefix: str,
    name: str,
    *,
    agents: Agents | None = None,
) -> tuple[list[ChatSummary], list[ChatSummary]]:
    """Every direct and pair chat of one agent, (open, archived), the latest activity first;
    its direct chat is shown before anything was said in it, as in the list."""
    cache = agg.cache
    require_sees_chats()
    agents = agents or await Agents.load(cache)
    open_ = await cache.agents.list_member_conversations(prefix)
    archived = await cache.agents.list_member_conversations(prefix, archived=True)
    shown, gone = await _open_and_archived(cache, agents, open_, archived, sup)
    if f"{DIRECT_PREFIX}{prefix}" not in {c.id for c in [*open_, *archived]}:
        shown.append(_unstarted_direct(prefix, name, agents))
    return shown, gone


async def group_conversations(
    agg: AggregatorService,
    sup: Supervisor | None,
    group_id: str,
    *,
    agents: Agents | None = None,
) -> tuple[list[ChatSummary], list[ChatSummary]]:
    """Every chat of one group, (open, archived), the latest activity first."""
    cache = agg.cache
    require_sees_chats()
    agents = agents or await Agents.load(cache)
    open_ = await cache.agents.list_group_conversations(group_id)
    archived = await cache.agents.list_group_conversations(group_id, archived=True)
    return await _open_and_archived(cache, agents, open_, archived, sup)


async def page_chats(
    agg: AggregatorService,
    sup: Supervisor | None,
    *,
    archived: bool,
    limit: int,
    cursor: str | None,
) -> tuple[list[ChatSummary], str | None]:
    """One page of chats, the latest activity first, and the cursor of the next page (the
    archived ones alone with ``archived``)."""
    cache = agg.cache
    require_sees_chats()
    query = f"agent_chats:archived={archived}"
    after = read_item_cursor(cursor, query)
    found = await cache.agents.list_chats(before=after, limit=limit + 1, archived=archived)
    page = found[:limit]
    more = len(found) > limit
    agents = await Agents.load(cache)
    last = page[-1] if page else None
    following = item_cursor(last.last_activity_at, last.id, query) if more and last else None
    return await _summaries(cache, agents, page, sup), following


async def list_chats(
    agg: AggregatorService,
    sup: Supervisor | None = None,
    *,
    agents: Agents | None = None,
    with_archived: bool = True,
) -> ChatList:
    """Every chat, newest activity first; agents with no messages yet have their direct chat.

    Without ``with_archived`` the archived list is left empty: only archived chats holding a
    waiting message are summarized, for their titles in the queue."""
    cache = agg.cache
    require_sees_chats()
    agents = agents or await Agents.load(cache)
    active: dict[str, str] = {m.key_prefix: m.name for m in agents.managed.values()}
    for agent in await messaging.list_agents(cache):
        active.setdefault(agent.prefix, agent.display_name)
    chats = await cache.agents.list_chats(before=None, limit=MAX_CHATS, archived=False)
    rows = await _ChatRows.load(cache, chats)
    await agents.learn_owners([*active, *(post.from_prefix for post in rows.last.values())])
    active = {p: n for p, n in active.items() if not await agents.is_owner(p)}
    held_rows = await cache.agents.list_held(None)
    waiting = _held_counts(held_rows)
    recent: list[ChatSummary] = []
    older: list[ChatSummary] = []
    started: set[str] = set()
    unread = await cache.agents.get_newest_unread_by_chat(chat_routing.LOOPBACK_PREFIX)
    for chat in chats:
        summary = await _summary(
            agents, chat, rows, waiting.get(chat.id, 0), unread.get(chat.id), sup
        )
        started.add(chat.id)
        is_recent = any(m.prefix in active for m in summary.members)
        (recent if is_recent else older).append(summary)
    stored = await cache.agents.list_chats(before=None, limit=MAX_CHATS, archived=True)
    listed = stored if with_archived else [c for c in stored if c.id in waiting]
    archived = await _summaries(cache, agents, listed, None)
    # Started means it exists, archived or past the newest MAX_CHATS too: a real direct chat
    # must not come back as an empty one.
    started.update(c.id for c in stored)
    missing = [f"{DIRECT_PREFIX}{p}" for p in active if f"{DIRECT_PREFIX}{p}" not in started]
    existing = await cache.agents.get_chats(missing)
    started.update(existing)
    # An open direct chat older than the listed ones is still how its agent is reached.
    recent.extend(
        await _summaries(cache, agents, [c for c in existing.values() if not c.archived_at], sup)
    )
    for prefix, name in active.items():
        if f"{DIRECT_PREFIX}{prefix}" not in started:
            recent.append(_unstarted_direct(prefix, name, agents))
    titles = {c.id: c.title for c in [*recent, *older, *archived]}
    held = await _held_queue(cache, held_rows, titles)
    return ChatList(
        recent=recent, older=older, archived=archived if with_archived else [], held=held
    )


def managed_members(agents: Agents) -> list[MemberView]:
    """Each agent this server runs, as it shows in a chat's member list, by name."""
    rows = sorted(agents.managed.values(), key=lambda r: r.name.casefold())
    return [agents.member(r.key_prefix, r.name) for r in rows]


def _over_hop_limit(held: str | None, hop: int) -> bool:
    return held == "approval" and hop > chat_routing.MAX_HOPS


async def _held_queue(
    cache: UnifiedCache, rows: Sequence[StoredChatMessage], titles: dict[str, str]
) -> list[HeldView]:
    prefixes = list({p for r in rows for p in (r.from_prefix, r.to_prefix)})
    names = await cache.agents.list_agent_names(prefixes)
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
    agent = await cache.agents.get_agent(prefix)
    name = str(agent["display_name"]) if agent else prefix
    return _unstarted_direct(prefix, name, await Agents.load(cache))


async def get_chat_summary(agg: AggregatorService, chat_id: str) -> ChatSummary:
    """A chat's list row, including an agent's direct chat before its first message."""
    cache = agg.cache
    require_sees_chats()
    chat = await cache.agents.get_chat(chat_id)
    if chat is None:
        return await _unstarted_summary(cache, chat_id)
    agents = await Agents.load(cache)
    rows = await _ChatRows.load(cache, [chat])
    waiting = (await cache.agents.count_held_by_chat([chat_id])).get(chat_id, 0)
    return await _summary(agents, chat, rows, waiting)


class _PostReader:
    """Turns stored posts into bubbles with statuses, for one chat."""

    def __init__(
        self,
        chat: StoredChat,
        agents: Agents,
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
    async def load(
        cls, cache: UnifiedCache, chat: StoredChat, agents: Agents | None = None
    ) -> _PostReader:
        return cls(
            chat,
            agents or await Agents.load(cache),
            await member_names(cache, chat.id),
            await cache.agents.get_last_post_seqs(chat.id),
            chat.paused_at is not None and await cache.agents.is_chat_paused_by_you(chat.id),
        )

    async def read(self, cache: UnifiedCache, posts: Sequence[StoredPost]) -> list[PostView]:
        await self.agents.learn_owners(_post_prefixes(posts))
        ids = [m.id for p in posts for m in p.messages]
        turns = await cache.agents.get_latest_turns(ids)
        replies = await cache.agents.get_reply_turns([p.post_id for p in posts])
        links = await _wikilinks(cache, posts)
        runs = await pages_of_messages(cache, ids)
        return [
            await self._post(
                post,
                turns,
                replies.get(post.post_id),
                links,
                next((runs[m.id] for m in post.messages if m.id in runs), None),
            )
            for post in posts
        ]

    async def _post(
        self,
        post: StoredPost,
        turns: dict[str, StoredTurn],
        reply: ReplyTurn | None,
        links: dict[str, list[str]],
        run: RunPage | None = None,
    ) -> PostView:
        mentions = post.mentions
        recipients = [] if post.notice else await self._recipients(post, turns)
        return PostView(
            id=post.post_id,
            chat_id=post.chat_id,
            author=await author(self.agents, post, self.names),
            author_prefix=post.from_prefix,
            mine=not post.notice and await self.agents.is_owner(post.from_prefix),
            body=post.body,
            rendered_body=await render_markdown_off_loop(post.body, links, create_missing=False),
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
            run=run,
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


def _post_prefixes(posts: Iterable[StoredPost]) -> list[str]:
    """Whose owner check a page of posts needs: each sender and each recipient."""
    return [p for post in posts for p in (post.from_prefix, *(m.to_prefix for m in post.messages))]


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
    agg: AggregatorService,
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
    cache = agg.cache
    require_sees_chats()
    chat = await cache.agents.get_chat(chat_id)
    if chat is None:
        summary = await _unstarted_summary(cache, chat_id)
        return ChatView(summary, [], [], [], _progress(sup, summary), None)
    agents = await Agents.load(cache)
    newest = None
    if before is None:
        newest = await cache.agents.get_newest_unread(chat_id, chat_routing.LOOPBACK_PREFIX)
    held = await cache.agents.list_held(chat_id)
    rows = await _ChatRows.load(cache, [chat])
    if through is not None:
        page, cursor = await _posts_through(cache, chat_id, through)
    else:
        page = await cache.agents.list_chat_posts(chat_id, before=before, limit=limit + 1)
        more = len(page) > limit
        page = page[1:] if more else page
        cursor = page[0].post_id if more and page else None
    # One owner read covers the last post the summary shows and every post of the page.
    await agents.learn_owners(_post_prefixes([*rows.last.values(), *page]))
    summary = await _summary(agents, chat, rows, len(held), newest, sup)
    reader = _PostReader(
        chat,
        agents,
        rows.names[chat.id],
        await cache.agents.get_last_post_seqs(chat_id),
        chat.id in rows.paused_by_you,
    )
    views = await reader.read(cache, page)
    queued = [p for p in views if _is_queued(p)]
    return ChatView(
        chat=summary,
        posts=[p for p in views if not _is_queued(p)],
        queued=queued if before is None else [],
        held=[row.id for row in held],
        progress=_progress(sup, summary),
        next_cursor=cursor,
    )


async def _posts_through(
    cache: UnifiedCache, chat_id: str, post_id: str
) -> tuple[list[StoredPost], str | None]:
    """The chat's posts from ``REVEAL_CONTEXT`` before ``post_id`` to the newest, and the cursor
    for the ones before those."""
    post = await cache.agents.get_post(post_id)
    if post is None or post.chat_id != chat_id:
        raise NotFoundError("That message is no longer in the conversation.")
    page = await cache.agents.list_chat_posts(
        chat_id, before=None, limit=REVEAL_MAX + REVEAL_CONTEXT + 1
    )
    at = next((n for n, p in enumerate(page) if p.post_id == post_id), None)
    if at is None or len(page) - at - 1 > REVEAL_MAX:
        raise ValidationError(
            field="through",
            reason=f"That message is more than {REVEAL_MAX} messages back; scroll up to it.",
        )
    page = page[max(0, at - REVEAL_CONTEXT) :]
    older = await cache.agents.count_chat_posts(chat_id, before=page[0].post_id)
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


async def read_post(agg: AggregatorService, post_id: str) -> PostView:
    """The bubble of one post, such as the one just written."""
    cache = agg.cache
    require_sees_chats()
    post = await cache.agents.get_post(post_id)
    if post is None:
        raise NotFoundError(f"post not found: {post_id}")
    chat = await cache.agents.get_chat(post.chat_id)
    if chat is None:
        raise NotFoundError(f"conversation not found: {post.chat_id}")
    reader = await _PostReader.load(cache, chat)
    return (await reader.read(cache, [post]))[0]


async def post_steps(agg: AggregatorService, post_id: str) -> list[dict[str, str]]:
    """The steps an agent took to write one answer, as its turn stored them."""
    cache = agg.cache
    require_sees_chats()
    if await cache.agents.get_post(post_id) is None:
        raise NotFoundError(f"post not found: {post_id}")
    return await cache.agents.get_reply_steps(post_id)


async def count_waiting(agg: AggregatorService, sup: Supervisor | None = None) -> int:
    """The Agents badge: agents' messages waiting for the person's approval, tool calls waiting
    for their Allow or Deny, and automations' runs waiting for their Run or Skip."""
    cache = agg.cache
    if not sees_agent_chats():
        return 0
    waiting = await cache.agents.count_held() + await cache.automation_agents.count_waiting_runs()
    return waiting + (sup.count_asks() if sup is not None else 0)


__all__ = [
    "ChatList",
    "ChatSummary",
    "ChatView",
    "PostView",
    "RecipientView",
    "chat_view",
    "count_waiting",
    "get_chat_summary",
    "group_conversations",
    "list_chats",
    "member_conversations",
    "page_chats",
    "read_post",
]
