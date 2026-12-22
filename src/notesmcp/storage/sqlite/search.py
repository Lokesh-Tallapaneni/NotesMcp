"""Search on SQLite: the FTS5 table ``items_search`` (porter tokenizer), ranked by bm25."""

from __future__ import annotations

from typing import Any

from notesmcp.storage.contract import Database, SearchClause, SearchMatch, is_whole_word_only

# The same projection the items_search triggers keep; used to index rows again from scratch.
_REINDEX_SQL = """
INSERT INTO items_search(rowid, title, body, ids, tags, project, meta)
SELECT i.rowid, i.title, i.body,
  CASE WHEN i.source = 'local' THEN '' ELSE COALESCE(i.external_id, '') END || ' ' || i.source,
  COALESCE((SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id
            WHERE it.item_id = i.id), ''),
  COALESCE((SELECT p.name FROM projects p WHERE p.id = i.project_id), ''),
  CASE WHEN json_valid(i.raw_payload) THEN
    COALESCE(json_extract(i.raw_payload, '$.state'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.work_item_type'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.assignee.displayName'), '') || ' ' ||
    COALESCE(json_extract(i.raw_payload, '$.assignee.uniqueName'), '')
  ELSE '' END
FROM items i
"""
_JOIN = "JOIN items_search ON items_search.rowid = items.rowid"
# items_search_titles (migration 0081) reads titles from items; this runs one of its commands.
_TITLES_COMMAND = "INSERT INTO items_search_titles(items_search_titles) VALUES (?)"
# Column weights: title, body, ids, tags, project, meta.
_RANK = "bm25(items_search, 5.0, 1.0, 8.0, 2.0, 1.0, 1.0)"
_SNIPPET = "snippet(items_search, -1, char(2), char(3), '…', 12)"


def _group(parts: list[str], joiner: str) -> str:
    return parts[0] if len(parts) == 1 else "(" + f" {joiner} ".join(parts) + ")"


def _term(word: str) -> str:
    return f'"{word}"' if is_whole_word_only(word) else f'"{word}"*'


def fts_query(clauses: list[SearchClause]) -> str:
    """``"pay"* AND "rent"*``: quoted prefix terms, so user text never becomes FTS syntax."""
    rendered = [
        (left_out, _group([_group([_term(w) for w in alt], "AND") for alt in alts], "OR"))
        for left_out, alts in clauses
    ]
    kept = [part for left_out, part in rendered if not left_out]
    if not kept:
        return ""
    query = _group(kept, "AND") if len(kept) < len(rendered) else " AND ".join(kept)
    return query + "".join(f" NOT {part}" for left_out, part in rendered if left_out)


class SqliteSearch:
    """``SearchIndex`` over FTS5; its statements run in the caller's block on ``db``."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def match(self, clauses: list[SearchClause]) -> SearchMatch:
        return SearchMatch(
            joins=_JOIN,
            where="items_search MATCH ?",
            params=(fts_query(clauses),),
            rank=_RANK,
            snippet=_SNIPPET,
        )

    def phrase(self, words: list[str]) -> SearchMatch:
        return SearchMatch(
            joins=_JOIN,
            where="items_search MATCH ?",
            params=('body : "' + " ".join(words) + '"',),
            rank=_RANK,
            snippet=_SNIPPET,
        )

    def title_candidates(self, text: str) -> tuple[str, tuple[Any, ...]] | None:
        # A trigram LIKE needs three literal characters and takes no ESCAPE; it folds case
        # beyond ASCII, so for ASCII text it keeps every row lower(title) LIKE would.
        if not text.isascii() or len(text) < 3 or any(c in text for c in "%_\\"):
            return None
        return (
            "rowid IN (SELECT rowid FROM items_search_titles WHERE title LIKE ?)",
            (f"%{text}%",),
        )

    async def rebuild(self) -> None:
        await self._db.execute("DELETE FROM items_search")
        await self._db.execute(_REINDEX_SQL)
        await self._db.execute(_TITLES_COMMAND, ("rebuild",))

    async def optimize(self) -> None:
        # Merges FTS segments; keeps queries fast as the index grows.
        await self._db.execute("INSERT INTO items_search(items_search) VALUES ('optimize')")
        await self._db.execute(_TITLES_COMMAND, ("optimize",))

    async def indexed_count(self) -> int:
        # docsize holds one row per indexed document.
        row = await self._db.fetch_one("SELECT COUNT(*) FROM items_search_docsize")
        return int(row[0]) if row else 0

    async def reindex_tag_items(self, tag_id: str) -> None:
        owned = "SELECT item_id FROM item_tags WHERE tag_id = ?"
        await self._db.execute(
            "DELETE FROM items_search WHERE rowid IN "
            f"(SELECT rowid FROM items WHERE id IN ({owned}))",
            (tag_id,),
        )
        await self._db.execute(f"{_REINDEX_SQL} WHERE i.id IN ({owned})", (tag_id,))


__all__ = ["SqliteSearch", "fts_query"]
