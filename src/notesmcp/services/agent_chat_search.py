"""Searching agent chats, and how a conversation is named in its agent's or group's list."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol

from notesmcp.core.errors import NotFoundError, ValidationError
from notesmcp.services.agent_chat_access import (
    Agents,
    MemberView,
    author,
    chat_title,
    require_sees_chats,
)
from notesmcp.services.agent_chats import member_names

if TYPE_CHECKING:
    from collections.abc import Sequence

    from notesmcp.cache import StoredChat
    from notesmcp.cache.unified import UnifiedCache

# The shortest text worth a scan, how many posts one search lists, a snippet's length.
SEARCH_MIN: Final = 2
SEARCH_LIMIT: Final = 30
SNIPPET_CHARS: Final = 160
FIRST_CONVERSATION: Final = "First conversation"
NEW_CONVERSATION: Final = "New conversation"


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
        row = await cache.agents.get_managed_agent(ref)
        if row is None:
            raise NotFoundError(f"managed agent not found: {ref}")
        return {"kinds": _ONE_AGENT_KINDS, "member": row.key_prefix}
    if kind == "group" and ref:
        if await cache.agents.get_agent_group(ref) is None:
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
    group_id = await cache.agents.get_chat_group(chat.id)
    if group_id is not None:
        group = await cache.agents.get_agent_group(group_id)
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
    require_sees_chats()
    text = " ".join(text.split())
    if len(text) < SEARCH_MIN:
        raise ValidationError(field="q", reason=f"Type at least {SEARCH_MIN} characters.")
    scope = await _scope(cache, within)
    posts = await cache.agents.search_chat_posts(text, chat_id=chat_id, limit=SEARCH_LIMIT, **scope)
    agents = await Agents.load(cache)
    chats: dict[str, tuple[StoredChat, dict[str, str], str]] = {}
    hits: list[SearchHit] = []
    for post in posts:
        if post.chat_id not in chats:
            chat = await cache.agents.get_chat(post.chat_id)
            if chat is None:
                continue
            names = await member_names(cache, chat.id)
            members = [agents.member(prefix, name) for prefix, name in names.items()]
            title = await _hit_title(cache, chat, members, chat_title(chat, members))
            chats[post.chat_id] = (chat, names, title)
        chat, names, title = chats[post.chat_id]
        hits.append(
            SearchHit(
                chat_id=chat.id,
                chat_title=title,
                archived=chat.archived_at is not None,
                post_id=post.post_id,
                author=await author(agents, post, names),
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
    "FIRST_CONVERSATION",
    "NEW_CONVERSATION",
    "SEARCH_LIMIT",
    "SearchHit",
    "conversation_title",
    "search_posts",
]
