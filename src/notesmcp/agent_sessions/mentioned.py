"""Notes and tasks the person names with ``[[Title]]``: their current text goes to the agent.

Only the person's own messages are read for names, so an agent cannot use ``[[...]]`` to read a
note through another agent's turn. The text is read when the turn starts, so an edit made while
the message waited is what the agent gets.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agent_sessions.fence import fence
from notesmcp.core.wikilinks import extract_wikilink_titles

if TYPE_CHECKING:
    from notesmcp.cache import UnifiedCache

__all__ = [
    "MENTIONED_CUT",
    "MENTIONED_HEAD",
    "MENTIONED_MAX_BYTES",
    "MENTIONED_MAX_ITEMS",
    "mentioned_items",
]

MENTIONED_HEAD: Final = "Notes and tasks the person named in this message, as they are now:"
MENTIONED_CUT: Final = "[cut here: the rest is longer than an agent is sent]"
MENTIONED_MAX_ITEMS: Final = 3
MENTIONED_MAX_BYTES: Final = 4 * 1024


async def mentioned_items(
    cache: UnifiedCache, bodies: Iterable[str], *, marker: str, fenced: bool = False
) -> str:
    """The prompt section for every ``[[Title]]`` in ``bodies``; empty when none is named.

    ``cache`` is what the agent's key may read: a fenced agent gets only its projects' items,
    as its tools would (``fenced`` words a miss for it).
    """
    titles: list[str] = []
    for body in bodies:
        titles += [t for t in extract_wikilink_titles(body) if t.casefold() not in _folded(titles)]
    if not titles:
        return ""
    sent, left = titles[:MENTIONED_MAX_ITEMS], titles[MENTIONED_MAX_ITEMS:]
    ids = await cache.find_item_ids_by_title(sent)
    rows = {
        r["id"]: r
        for r in await cache.get_item_rows_by_ids(sorted({i for v in ids.values() for i in v}))
    }
    parts = [
        _part(title, [rows[i] for i in ids.get(title.casefold(), []) if i in rows], marker, fenced)
        for title in sent
    ]
    parts += [
        f"[[{title}]]: not sent; at most {MENTIONED_MAX_ITEMS} are sent with a message."
        for title in left
    ]
    return MENTIONED_HEAD + "\n" + "\n\n".join(parts) + "\n\n"


def _part(title: str, rows: list[dict[str, Any]], marker: str, fenced: bool) -> str:
    if not rows:
        where = " in your projects" if fenced else ""
        return f"[[{title}]]: no note or task{where} has this title."
    row = max(rows, key=lambda r: str(r["updated_at"]))
    kind = "Task" if row["is_task"] else "Note"
    state = (" (done)" if row["done"] else "") if row["is_task"] else ""
    same = (
        f" {len(rows)} items have this title; this is the one changed last."
        if len(rows) > 1
        else ""
    )
    head = f"{kind} “{row['title']}”{state}.{same}"
    text = fence(_cut(row["body"] or "(empty)"), marker=marker, writer=f"the {kind.lower()}")
    return f"{head}\n{text}"


def _cut(body: str) -> str:
    data = body.encode("utf-8")
    if len(data) <= MENTIONED_MAX_BYTES:
        return body
    return data[:MENTIONED_MAX_BYTES].decode("utf-8", errors="ignore") + "\n" + MENTIONED_CUT


def _folded(titles: list[str]) -> set[str]:
    return {t.casefold() for t in titles}
