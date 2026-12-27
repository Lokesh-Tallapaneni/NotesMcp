"""Searching agent chats, and how a conversation is named in its agent's or group's list."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from notesmcp.core.errors import ValidationError
from notesmcp.core.plain_text import plain_words
from notesmcp.services._agent_reads import (
    member_names_of_chats,
    require_group,
    require_managed_agent,
)
from notesmcp.services.agent_chat_access import (
    Agents,
    MemberView,
    author,
    chat_title,
    members_title,
    require_sees_chats,
)
from notesmcp.services.agent_chats import NEW_CONVERSATION, ChatRef, is_later_direct

if TYPE_CHECKING:
    from collections.abc import Sequence

    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import StoredChat
    from notesmcp.cache.unified import UnifiedCache

# The shortest text worth a scan, how many posts one search lists, a snippet's length.
SEARCH_MIN: Final = 2
SEARCH_LIMIT: Final = 30
SNIPPET_CHARS: Final = 160
FIRST_CONVERSATION: Final = "First conversation"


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


WITHIN_HELP: Final = "within is agents, groups, runs, agent:<id> or group:<id>"


async def _scope(cache: UnifiedCache, within: str | None) -> dict[str, Any]:
    """The search filters of a tab (agents, groups, runs) or a page ("agent:<id>", "group:<id>")."""
    if within is None:
        return {}
    if within == "agents":
        return {"kinds": _ONE_AGENT_KINDS, "runs": False}
    if within == "runs":
        return {"runs": True}
    if within == "groups":
        return {"kinds": ("group",)}
    kind, _, ref = within.partition(":")
    if kind == "agent" and ref:
        row = await require_managed_agent(cache, ref)
        return {"kinds": _ONE_AGENT_KINDS, "member": row.key_prefix, "runs": False}
    if kind == "group" and ref:
        await require_group(cache, ref)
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
    if title == owner and not is_later_direct(chat):
        return FIRST_CONVERSATION
    return NEW_CONVERSATION if title in (owner, untitled) else title


def _hit_title(
    chat: StoredChat,
    members: Sequence[MemberView],
    title: str,
    group_id: str | None,
    group_names: dict[str, str],
) -> str:
    """ "Planner · Release notes": the agent or group, then the conversation."""
    untitled = members_title(chat.id, members)
    if group_id is not None:
        owner = group_names.get(group_id, untitled)
    elif chat.kind == "direct" and len(members) == 1:
        owner = members[0].name
    else:
        return title
    return f"{owner} · {conversation_title(chat, title, owner=owner, untitled=untitled)}"


async def search_posts(
    agg: AggregatorService, text: str, *, chat_id: str | None = None, within: str | None = None
) -> list[SearchHit]:
    """Posts that contain ``text``, newest first: in every chat, in ``chat_id``, or ``within``
    one tab or one agent's or group's conversations."""
    cache = agg.cache
    require_sees_chats()
    text = " ".join(text.split())
    if len(text) < SEARCH_MIN:
        raise ValidationError(field="q", reason=f"Type at least {SEARCH_MIN} characters.")
    scope = await _scope(cache, within)
    posts = await cache.agents.search_chat_posts(text, chat_id=chat_id, limit=SEARCH_LIMIT, **scope)
    agents = await Agents.load(cache)
    # Each chat's rows are read once for all hits: a constant number of reads per search.
    found = await cache.agents.get_chats(list(dict.fromkeys(p.chat_id for p in posts)))
    names = await member_names_of_chats(cache, list(found))
    groups = await cache.agents.get_chat_groups(list(found))
    group_names = await cache.agents.get_agent_group_names(sorted(set(groups.values())))
    await agents.learn_owners(p.from_prefix for p in posts if p.chat_id in found)
    titles: dict[str, str] = {}
    for chat in found.values():
        members = [agents.member(prefix, name) for prefix, name in names[chat.id].items()]
        titles[chat.id] = _hit_title(
            chat, members, chat_title(chat, members), groups.get(chat.id), group_names
        )
    return [
        SearchHit(
            chat_id=post.chat_id,
            chat_title=titles[post.chat_id],
            archived=found[post.chat_id].archived_at is not None,
            post_id=post.post_id,
            author=await author(agents, post, names[post.chat_id]),
            created_at=post.created_at,
            snippet=_snippet(post.body, text),
        )
        for post in posts
        if post.chat_id in found
    ]


def _snippet(body: str, text: str) -> str:
    # Only the text around the match is read: cleaning up all of a long message takes too long.
    found = max(_find(text, body), 0)
    first, last = max(0, found - SNIPPET_CHARS), found + len(text) + SNIPPET_CHARS
    around = body[first:last]
    line = plain_words(around)
    # A match inside the marks themselves (a link's address) is shown as written.
    if _find(text, line) < 0:
        line = " ".join(around.split())
    at = max(_find(text, line), 0)
    start = max(0, at - (SNIPPET_CHARS - len(text)) // 2)
    end = min(len(line), start + SNIPPET_CHARS)
    start = max(0, end - SNIPPET_CHARS)
    return (
        ("…" if start or first else "")
        + line[start:end].strip()
        + ("…" if end < len(line) or last < len(body) else "")
    )


def _find(text: str, body: str) -> int:
    """Where ``text`` is in ``body``, whatever its case, or -1. Never a place in ``body.lower()``:
    lowering "İ" makes it longer, and every place after it is off."""
    found = re.search(re.escape(text), body, re.IGNORECASE)
    return found.start() if found else -1


__all__ = [
    "FIRST_CONVERSATION",
    "SEARCH_LIMIT",
    "SearchHit",
    "conversation_title",
    "search_posts",
]
