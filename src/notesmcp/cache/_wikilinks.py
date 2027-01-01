"""``[[Title]]`` links: finding items by title, and keeping links right as titles change.

The titles a body names are stored whether or not an item has them, so a link connects when its
item appears, and a renamed item is still found by the titles it had before.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from notesmcp.cache._types import chunks, contains_pattern, fenced_items_sql, fold_function
from notesmcp.core.models import LinkType
from notesmcp.core.wikilinks import (
    WIKILINK_ORIGIN,
    extract_wikilink_titles,
    normalize_title,
    plain_title,
)

if TYPE_CHECKING:
    from notesmcp.core.fence import Fence
    from notesmcp.storage.contract import Database, Row

_CHUNK: Final = 500
# Rows read to find a title that reads the same as a link; enough for any real name clash.
_PLAIN_TITLE_SCAN: Final = 200
_ADD_LINK = (
    "INSERT INTO item_links (from_item_id, to_item_id, link_type, created_at, origin) "
    f"VALUES (?, ?, '{LinkType.REFERENCES.value}', ?, '{WIKILINK_ORIGIN}') ON CONFLICT DO NOTHING"
)
_ADD_TITLE = (
    "INSERT INTO item_wikilinks (from_item_id, title_key, title, to_item_id) "
    "VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING"
)
# Links that open nothing yet, or whose item is in the archive.
_WAITING = (
    "SELECT w.from_item_id, w.title_key, w.title, w.to_item_id FROM item_wikilinks w "
    "LEFT JOIN items i ON i.id = w.to_item_id WHERE (i.id IS NULL OR i.archived = 1)"
)


def title_keys(title: str) -> frozenset[str]:
    """The keys a link may name ``title`` by: as stored, and as it reads without markup."""
    return frozenset({normalize_title(title), normalize_title(plain_title(title))} - {""})


async def find_ids_by_title(
    db: Database, fence: Fence | None, titles: Sequence[str]
) -> dict[str, list[str]]:
    """Ids of the live items each title names, by casefolded title; see the cache method."""
    sql, params = fenced_items_sql(fence, "id")
    found: dict[str, list[str]] = {}
    for chunk in chunks(list(titles), _CHUNK):
        async with db.query(
            "SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0 "
            f"AND title COLLATE NOCASE IN ({','.join('?' * len(chunk))}){sql} ORDER BY created_at",
            (*chunk, *params),
        ) as cur:
            async for row in cur:
                found.setdefault(str(row["title"]).casefold(), []).append(str(row["id"]))
    for title in titles:
        if title.casefold() not in found and (
            ids := await _ids_by_plain_title(db, title, sql, params)
        ):
            found[title.casefold()] = ids
    missing = [t for t in titles if t.casefold() not in found]
    by_old_title = await _ids_by_old_title(db, fence, [normalize_title(t) for t in missing])
    for title in missing:
        if renamed := by_old_title.get(normalize_title(title)):
            found[title.casefold()] = renamed
    return found


async def _ids_by_plain_title(
    db: Database, title: str, fence: str, fence_params: Sequence[Any]
) -> list[str]:
    """Items whose title reads as ``title`` without markup; its words narrow the scan."""
    wanted = normalize_title(title)
    words = wanted.split()
    if not words:
        return []
    fold = fold_function(wanted)
    likes = " AND ".join(f"{fold}(title) LIKE ? ESCAPE '!'" for _ in words)
    ids: list[str] = []
    async with db.query(
        f"SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0 AND {likes}"
        f"{fence} ORDER BY created_at LIMIT {_PLAIN_TITLE_SCAN}",
        (*(contains_pattern(w) for w in words), *fence_params),
    ) as cur:
        async for row in cur:
            if normalize_title(plain_title(str(row["title"]))) == wanted:
                ids.append(str(row["id"]))
    return ids


async def _ids_by_old_title(
    db: Database, fence: Fence | None, keys: Sequence[str]
) -> dict[str, list[str]]:
    """Live items that had each title before they were renamed."""
    sql, params = fenced_items_sql(fence, "a.item_id")
    found: dict[str, list[str]] = {}
    for chunk in chunks(list(keys), _CHUNK):
        async with db.query(
            "SELECT a.title_key, a.item_id FROM item_title_aliases a "
            "JOIN items ON items.id = a.item_id "
            "WHERE items.archived = 0 AND items.is_placeholder = 0 "
            f"AND a.title_key IN ({','.join('?' * len(chunk))}){sql} "
            "ORDER BY items.created_at, a.item_id",
            (*chunk, *params),
        ) as cur:
            async for row in cur:
                found.setdefault(str(row["title_key"]), []).append(str(row["item_id"]))
    return found


async def index_wikilinks(db: Database, item_id: str, body: str) -> None:
    """Store the titles ``body`` names, in the block the body itself was written in.

    A title named before keeps the item its link is connected to.
    """
    rows = await db.fetch_all(
        "SELECT title_key, to_item_id FROM item_wikilinks WHERE from_item_id = ?", (item_id,)
    )
    if rows:
        await db.execute("DELETE FROM item_wikilinks WHERE from_item_id = ?", (item_id,))
    if "[[" not in body:
        return
    connected = {str(r["title_key"]): r["to_item_id"] for r in rows}
    titles = await asyncio.to_thread(extract_wikilink_titles, body)
    await db.executemany(
        _ADD_TITLE,
        [(item_id, key, t, connected.get(key)) for t in titles for key in (normalize_title(t),)],
    )


async def keep_old_title(db: Database, item_id: str, old: str, new: str) -> None:
    """Remember ``old`` as a title the item had; its current title needs no such row."""
    current = title_keys(new)
    marks = ",".join("?" * len(current))
    await db.execute(
        f"DELETE FROM item_title_aliases WHERE item_id = ? AND title_key IN ({marks})",
        (item_id, *current),
    )
    await db.executemany(
        "INSERT INTO item_title_aliases (title_key, item_id, title) VALUES (?, ?, ?) "
        "ON CONFLICT (title_key, item_id) DO UPDATE SET title = excluded.title",
        [(key, item_id, old) for key in sorted(title_keys(old) - current)],
    )


async def relink_title(db: Database, title: str, now: datetime) -> None:
    """Connect every waiting link that names ``title`` to the one live item it names now.

    Server-wide on purpose: a waiting link may sit in a note the writer cannot see. A link
    already connected to a live item stays there, whoever has the title now.
    """
    for key in sorted(title_keys(title)):
        rows = await db.fetch_all(f"{_WAITING} AND w.title_key = ?", (key,))
        if not rows:
            continue
        found = await find_ids_by_title(db, None, sorted({str(r["title"]) for r in rows}))
        for row in rows:
            ids = found.get(str(row["title"]).casefold(), [])
            if len(ids) == 1:
                await _connect(db, row, ids[0], now)


async def connect_wikilinks(
    db: Database, item_id: str, matches: Mapping[str, str], now: datetime
) -> None:
    """Connect an item's waiting links to ``matches`` (title key to item id), and drop the links
    its body no longer names."""
    for row in await db.fetch_all(f"{_WAITING} AND w.from_item_id = ?", (item_id,)):
        if to := matches.get(str(row["title_key"])):
            await _connect(db, row, to, now)
    await db.execute(
        "DELETE FROM item_links WHERE origin = ? AND from_item_id = ? AND to_item_id NOT IN "
        "(SELECT to_item_id FROM item_wikilinks "
        "WHERE from_item_id = ? AND to_item_id IS NOT NULL)",
        (WIKILINK_ORIGIN, item_id, item_id),
    )


async def _connect(db: Database, row: Row, to: str, now: datetime) -> None:
    """Point one ``item_wikilinks`` row at ``to``, and its link with it."""
    source, before = str(row["from_item_id"]), row["to_item_id"]
    if to == source:
        return
    await db.execute(
        "UPDATE item_wikilinks SET to_item_id = ? WHERE from_item_id = ? AND title_key = ?",
        (to, source, row["title_key"]),
    )
    await db.execute(_ADD_LINK, (source, to, now.isoformat()))
    if before is not None and before != to:
        await db.execute(
            "DELETE FROM item_links WHERE from_item_id = ? AND to_item_id = ? AND origin = ? "
            "AND NOT EXISTS (SELECT 1 FROM item_wikilinks w "
            "WHERE w.from_item_id = ? AND w.to_item_id = ?)",
            (source, before, WIKILINK_ORIGIN, source, before),
        )


async def index_stored_wikilinks(db: Database, now: datetime) -> None:
    """Index every stored body once and connect the links whose item appeared after the note."""
    async with db.query("SELECT id, body FROM items WHERE body LIKE '%[[%'") as cur:
        bodies = [(str(r["id"]), str(r["body"] or "")) async for r in cur]
    if not bodies:
        return
    named = await asyncio.to_thread(
        lambda: [(i, normalize_title(t), t) for i, b in bodies for t in extract_wikilink_titles(b)]
    )
    stored: dict[str, list[str]] = {}
    shown: dict[str, list[str]] = {}
    async with db.query(
        "SELECT id, title FROM items WHERE archived = 0 AND is_placeholder = 0"
    ) as cur:
        async for row in cur:
            stored.setdefault(normalize_title(row["title"]), []).append(str(row["id"]))
            shown.setdefault(normalize_title(plain_title(row["title"])), []).append(str(row["id"]))
    async with db.query(
        "SELECT from_item_id, to_item_id FROM item_links WHERE origin = ?", (WIKILINK_ORIGIN,)
    ) as cur:
        linked = {(str(r["from_item_id"]), str(r["to_item_id"])) async for r in cur}

    def target(source: str, key: str) -> str | None:
        ids = [i for i in stored.get(key) or shown.get(key, []) if i != source]
        # A title that became shared keeps the link made while one item had it.
        kept = [i for i in ids if (source, i) in linked] if len(ids) > 1 else ids
        return kept[0] if len(kept) == 1 else None

    rows = [(source, key, title, target(source, key)) for source, key, title in named]
    await db.executemany(_ADD_TITLE, rows)
    await db.executemany(
        _ADD_LINK, [(source, to, now.isoformat()) for source, _, _, to in rows if to is not None]
    )


__all__ = [
    "connect_wikilinks",
    "find_ids_by_title",
    "index_stored_wikilinks",
    "index_wikilinks",
    "keep_old_title",
    "relink_title",
    "title_keys",
]
