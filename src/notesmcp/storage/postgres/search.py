"""Search on Postgres: one weighted ``tsvector`` per item in ``items_search``, ranked by ts_rank.

The document holds each text twice, stemmed (``english``) and as typed (``simple``), so "running"
finds "runs" and a word English drops as too common ("the") is still found, as on SQLite.
"""

from __future__ import annotations

from typing import Any

from notesmcp.storage.contract import Database, SearchClause, SearchMatch, is_whole_word_only

# The query becomes the tsquery ``m.q`` once for the whole statement.
_JOIN = "JOIN items_search ON items_search.item_id = items.id CROSS JOIN (SELECT {query} AS q) AS m"
_PHRASE_JOIN = (
    "JOIN items_search ON items_search.item_id = items.id "
    "CROSS JOIN (SELECT phraseto_tsquery('simple', CAST(? AS text)) AS q) AS m"
)
# Weights for D, C, B, A: project and metadata, body, tags, title and ids (bm25 uses 1, 1, 2, 5-8).
# ts_rank, not ts_rank_cd: cover density costs about 60 us a row on prefix queries (2,000 hits:
# 117 ms against 1.7 ms), and exact title and id matches already come first in the ORDER BY.
_RANK = "-ts_rank('{0.2, 0.2, 0.4, 1.0}', items_search.doc, m.q, 32)"
# notesmcp_snippet (functions.sql): SQLite's snippet() — body window, else title, cuts marked.
_SNIPPET = "notesmcp_snippet(items.body, items.title, m.q)"
_UPSERT = (
    "INSERT INTO items_search (item_id, doc) SELECT i.id, items_search_document(i) FROM items i"
)


def _group(parts: list[str], joiner: str) -> str:
    return parts[0] if len(parts) == 1 else "(" + f" {joiner} ".join(parts) + ")"


def _term(word: str) -> str:
    # The typed form only: english drops a lone letter as a stop word.
    return (
        "to_tsquery('simple', CAST(? AS text))"
        if is_whole_word_only(word)
        else "notesmcp_search_term(?)"
    )


def ts_query(clauses: list[SearchClause]) -> tuple[str, list[str]]:
    """The tsquery expression for ``clauses`` and its parameters, one per word.

    Each word is a prefix matched stemmed or as typed (``notesmcp_search_term``), so a word the
    english stemmer drops as too common is still required, as on SQLite; words are joined with
    ``&&``, alternatives with ``||`` and a left-out clause with ``&& !!``.
    """
    rendered = [
        (left_out, _group([_group([_term(w) for w in alt], "&&") for alt in alts], "||"))
        for left_out, alts in clauses
    ]
    kept = [part for left_out, part in rendered if not left_out]
    left_out = [part for out, part in rendered if out]
    # Parameters follow the order the marks appear in: kept clauses first.
    ordered = [w for (out, alts) in clauses if not out for alt in alts for w in alt]
    ordered += [w for (out, alts) in clauses if out for alt in alts for w in alt]
    sql = " && ".join(kept) + "".join(f" && !!{part}" for part in left_out)
    return sql, ordered


class PostgresSearch:
    """``SearchIndex`` over a GIN-indexed tsvector table kept current by triggers."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def match(self, clauses: list[SearchClause]) -> SearchMatch:
        query, words = ts_query(clauses)
        return SearchMatch(
            joins=_JOIN.format(query=query),
            where="items_search.doc @@ m.q",
            params=tuple(words),
            rank=_RANK,
            snippet=_SNIPPET,
        )

    def phrase(self, words: list[str]) -> SearchMatch:
        return SearchMatch(
            joins=_PHRASE_JOIN,
            where="items_search.doc @@ m.q",
            params=(" ".join(words),),
            rank=_RANK,
            snippet=_SNIPPET,
        )

    def title_candidates(self, text: str) -> tuple[str, tuple[Any, ...]] | None:
        # items_search_title_trgm (migration 0081) serves lower(title) LIKE as it stands.
        return None

    async def rebuild(self) -> None:
        await self._db.execute("DELETE FROM items_search")
        await self._db.execute(_UPSERT)

    async def optimize(self) -> None:
        # A GIN index needs no merge step; autovacuum cleans its pending list.
        return None

    async def indexed_count(self) -> int:
        row = await self._db.fetch_one("SELECT COUNT(*) FROM items_search")
        return int(row[0]) if row else 0

    async def reindex_tag_items(self, tag_id: str) -> None:
        await self._db.execute(
            f"{_UPSERT} WHERE i.id IN (SELECT item_id FROM item_tags WHERE tag_id = ?) "
            "ON CONFLICT (item_id) DO UPDATE SET doc = EXCLUDED.doc",
            (tag_id,),
        )


__all__ = ["PostgresSearch", "ts_query"]
