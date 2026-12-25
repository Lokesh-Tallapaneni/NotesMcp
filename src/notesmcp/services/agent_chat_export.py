"""A chat with agents as one Markdown file, to keep or share outside NotesMCP."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final

from notesmcp.services._agent_reads import member_names
from notesmcp.services.agent_chat_access import Agents, author, require_sees_chats
from notesmcp.services.agent_chat_views import get_chat_summary

if TYPE_CHECKING:
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import ReplyTurn, StoredPost, UnifiedCache
    from notesmcp.core.clock import LocalDay

# The newest posts are kept when a chat is longer; the file says how many were left out.
EXPORT_MAX_POSTS: Final = 5000
_PAGE: Final = 200
_QUOTE_CHARS: Final = 120


@dataclass(frozen=True, slots=True)
class ChatExport:
    filename: str
    text: str


async def export_chat(agg: AggregatorService, chat_id: str, *, local_day: LocalDay) -> ChatExport:
    """Every post oldest first, each headed by its author and time in the server's zone."""
    cache = agg.cache
    require_sees_chats()
    summary = await get_chat_summary(agg, chat_id)
    posts, cut = await _posts(cache, chat_id)
    agents = await Agents.load(cache)
    names = await member_names(cache, chat_id)
    authors = {p.post_id: await author(agents, p, names) for p in posts}
    quotes = {p.post_id: _first_line(p.body) for p in posts}
    replies = await cache.agents.get_reply_turns([p.post_id for p in posts])
    now = local_day.now()
    members = ", ".join(m.name for m in summary.members) or "none"
    lines = [
        f"# {summary.title}",
        "",
        f"Exported from NotesMCP on {_when(now)}. Members: {members}.",
        "",
    ]
    if cut:
        lines += [f"_The {cut} oldest messages are not included._", ""]
    if not posts:
        lines += ["No messages yet.", ""]
    for post in posts:
        at = datetime.fromisoformat(post.created_at).astimezone(local_day.zone)
        lines += ["---", "", f"**{authors[post.post_id]}** · {_when(at)}", ""]
        if post.reply_to:
            lines += [_reply_line(post.reply_to, authors, quotes), ""]
        lines += [post.body.rstrip(), ""]
        lines += _notes(post, replies.get(post.post_id))
    slug = re.sub(r"[^a-z0-9]+", "-", summary.title.lower()).strip("-")[:40] or "chat"
    return ChatExport(f"chat-{slug}-{now:%Y-%m-%d}.md", "\n".join(lines).rstrip() + "\n")


async def _posts(cache: UnifiedCache, chat_id: str) -> tuple[list[StoredPost], int]:
    """The chat's newest ``EXPORT_MAX_POSTS`` posts oldest first, and how many older ones there
    are; bodies past the cap are never loaded."""
    pages: list[list[StoredPost]] = []
    kept, before = 0, None
    while kept < EXPORT_MAX_POSTS:
        page = await cache.agents.list_chat_posts(
            chat_id, before=before, limit=min(_PAGE, EXPORT_MAX_POSTS - kept)
        )
        if not page:
            break
        pages.append(page)
        kept += len(page)
        before = page[0].post_id
    older = await cache.agents.count_chat_posts(chat_id, before=before) if before is not None else 0
    return [post for page in reversed(pages) for post in page], older


def _reply_line(reply_to: str, authors: dict[str, str], quotes: dict[str, str]) -> str:
    if reply_to not in authors:
        return "> Replying to an earlier message"
    return f"> Replying to {authors[reply_to]}: {quotes[reply_to]}"


def _notes(post: StoredPost, reply: ReplyTurn | None) -> list[str]:
    """What the chat shows beside the text: held or declined, and how many steps an answer took."""
    notes: list[str] = []
    if post.held == "approval":
        notes += ["_Waiting for approval; not sent yet._", ""]
    elif post.held == "declined":
        notes += ["_Declined; not sent._", ""]
    if reply is not None:
        parts = [f"Took {_elapsed(reply.took_s)}"] if reply.took_s is not None else []
        if reply.steps:
            parts.append(f"{reply.steps} step{'s' if reply.steps != 1 else ''}")
        if parts:
            notes += [f"_{' · '.join(parts)}._", ""]
    return notes


def _elapsed(seconds: int) -> str:
    """As the chat writes it: "0:07", "12:30", "1:02:05"."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def _first_line(body: str) -> str:
    line = next((x.strip() for x in body.splitlines() if x.strip()), "")
    return line if len(line) <= _QUOTE_CHARS else line[: _QUOTE_CHARS - 1] + "…"


def _when(at: datetime) -> str:
    return f"{at.day} {at:%b %Y, %H:%M}"


__all__ = ["EXPORT_MAX_POSTS", "ChatExport", "export_chat"]
