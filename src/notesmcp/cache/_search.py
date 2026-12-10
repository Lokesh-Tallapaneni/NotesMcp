"""Full-text index maintenance and ranked search."""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Collection
from hashlib import sha256
from typing import TYPE_CHECKING, Any

import aiosqlite

from notesmcp.cache._protocols import writes
from notesmcp.cache._types import FtsStatus, search_filters_sql, search_visibility_sql
from notesmcp.core.models import ItemQuery

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

_FTS_TOKEN = re.compile(r"[^\W_]+", flags=re.UNICODE)


def _mark_title(title: str, text: str) -> str:
    """The title with the first occurrence of ``text`` wrapped in ``[`` / ``]``."""
    at = title.lower().find(text.strip().lower())
    if at < 0:
        return title
    end = at + len(text.strip())
    return f"{title[:at]}[{title[at:end]}]{title[end:]}"


_MAX_WORDS = 12
_OPERATORS = frozenset({"OR", "AND", "NOT"})


def _group(parts: list[str], joiner: str) -> str:
    return parts[0] if len(parts) == 1 else "(" + f" {joiner} ".join(parts) + ")"


SearchClause = tuple[bool, list[list[str]]]  # (left out, alternatives, each a list of words)


def parse_search(text: str, words_of: Callable[[str], list[str]]) -> list[SearchClause]:
    """The clauses of a search: upper-case ``OR`` joins alternatives, ``NOT`` leaves one out.

    ``AND`` is the default; an operator with nothing to join is dropped, except a leading
    ``NOT``, which stays a word. ``words_of`` splits one chunk into the words it requires.
    """
    clauses: list[SearchClause] = []
    pending: str | None = None
    budget = _MAX_WORDS
    for chunk in text.split():
        if chunk in _OPERATORS and (clauses or chunk != "NOT"):
            pending = chunk if clauses else None
            continue
        words = words_of(chunk)[:budget]
        if not words:
            continue
        budget -= len(words)
        if pending == "OR":
            clauses[-1][1].append(words)
        else:
            clauses.append((pending == "NOT", [words]))
        pending = None
        if not budget:
            break
    return clauses


def _fts_query(text: str) -> str:
    """Build a safe FTS5 query: each user word becomes a quoted prefix term, all of them required.

    ``"veloce audi"`` → ``"veloce"* AND "audi"*``. Upper-case ``OR`` makes its neighbours
    alternatives, ``NOT word`` leaves out items with that word and ``AND`` is the default. An
    operator with nothing to join is dropped, except a leading ``NOT``, which stays a word so the
    search never turns into its opposite. User input cannot inject FTS syntax: tokens hold no
    quotes. Returns "" when the text has no indexable word characters.
    """
    clauses = parse_search(text, _FTS_TOKEN.findall)
    rendered = [
        (left_out, _group([_group([f'"{w}"*' for w in alt], "AND") for alt in alts], "OR"))
        for left_out, alts in clauses
    ]
    kept = [part for left_out, part in rendered if not left_out]
    if not kept:
        return ""
    query = _group(kept, "AND") if len(kept) < len(rendered) else " AND ".join(kept)
    return query + "".join(f" NOT {part}" for left_out, part in rendered if left_out)


# Same projection the items_search triggers maintain; used to rebuild the index from scratch.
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


async def reindex_tag_items(conn: aiosqlite.Connection, tag_id: str) -> None:
    """Rebuild the index rows of every item carrying ``tag_id`` (a tag renamed or moved onto)."""
    owned = "SELECT item_id FROM item_tags WHERE tag_id = ?"
    await conn.execute(
        f"DELETE FROM items_search WHERE rowid IN (SELECT rowid FROM items WHERE id IN ({owned}))",
        (tag_id,),
    )
    await conn.execute(f"{_REINDEX_SQL} WHERE i.id IN ({owned})", (tag_id,))


_MARK_OPEN, _MARK_CLOSE = "\x02", "\x03"
# What FTS5 puts where it cut the text; the snippet keeps it so a reader sees the text goes on.
_CUT = "\u2026"
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
# A link cut by the snippet window: its label starts before the window, or its target runs past it.
_CUT_LABEL_START = re.compile(r"^([^\[\]()]*)\]\([^)]*\)")
_CUT_TARGET_START = re.compile(r"^[^\s()\[\]]*\)[,.;:]?")
_CUT_LINK_END = re.compile(r"!?\[([^\]]*)\]\([^)]*$")
_TASK_BOX = re.compile(r"\[[ xX]\]\s*")
_HEADING_OR_BULLET = re.compile(r"(?m)^\s*(?:#{1,6}\s*|[-*+]\s+|\d+\.\s+|>\s*)")
_EMPHASIS = re.compile(r"\*\*|__|~~|`")
_TABLE_RULE = re.compile(r"(?:\|\s*:?-{3,}:?\s*)+\|?")


def tidy_snippet(raw: str) -> str:
    """Plain text with the matched words wrapped in ``[``/``]``, and ``…`` where it was cut.

    The index stores Markdown, so headings, bullets, task boxes, tables and links (also a link
    the snippet window cut in two) are removed first; the matches are marked with control
    characters while that happens and only turned into brackets at the end, so a ``[x]`` task
    box can never be mistaken for a highlight.
    """
    cut_before, cut_after = raw.startswith(_CUT), raw.endswith(_CUT)
    text = raw.removeprefix(_CUT).removesuffix(_CUT)
    if cut_before:
        text = _CUT_TARGET_START.sub("", _CUT_LABEL_START.sub(r"\1", text, count=1), count=1)
    text = _LINK.sub(r"\1", text)
    if cut_after:
        text = _CUT_LINK_END.sub(r"\1", text)
    text = _TASK_BOX.sub("", text)
    text = _HEADING_OR_BULLET.sub("", text)
    text = _EMPHASIS.sub("", text)
    text = _TABLE_RULE.sub(" ", text).replace("|", " ")
    text = text.replace("[", "").replace("]", "")
    text = re.sub(r"\s+", " ", text).strip()
    if text:
        text = (_CUT if cut_before else "") + text + (_CUT if cut_after else "")
    return text.replace(_MARK_OPEN, "[").replace(_MARK_CLOSE, "]")


class SearchMixin(CacheHost):
    """Full-text index maintenance and ranked search."""

    async def get_fts_status(self) -> FtsStatus:
        """Item rows vs documents in the search index (docsize holds one row per document)."""
        conn = self._require_conn()
        async with conn.execute("SELECT COUNT(*) AS n FROM items") as cur:
            items = int((await cur.fetchone())["n"])  # type: ignore[index]
        async with conn.execute("SELECT COUNT(*) AS n FROM items_search_docsize") as cur:
            indexed = int((await cur.fetchone())["n"])  # type: ignore[index]
        return FtsStatus(items=items, indexed=indexed)

    @writes
    async def rebuild_fts(self) -> None:
        """Re-index every item from scratch (repairs drift between items and the index)."""
        conn = self._require_conn()
        await conn.execute("DELETE FROM items_search")
        await conn.execute(_REINDEX_SQL)

    @writes
    async def optimize_fts(self) -> None:
        """Merge FTS segments; keeps queries fast as the index grows."""
        conn = self._require_conn()
        await conn.execute("INSERT INTO items_search(items_search) VALUES ('optimize')")

    async def search_item_rows(
        self,
        text: str,
        *,
        limit: int = 50,
        offset: int = 0,
        source: str | None = None,
        filters: ItemQuery | None = None,
    ) -> list[dict[str, Any]]:
        """Relevance-ranked search over title, body, ids, tags, project and provider metadata.

        FTS5 ``MATCH`` on ``items_search`` with the porter tokenizer. User text is sanitized into
        quoted prefix terms so FTS query syntax cannot be injected. Exact id / title matches rank
        first, then bm25 (title and id columns weighted up) with a boost for open and recently
        updated items. A query with no indexable words (``is:open`` alone) lists matching items
        newest-first instead.
        """
        pairs = await self.search_items_with_snippets(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return [row for row, _ in pairs]

    async def search_items_with_snippets(
        self,
        text: str,
        *,
        limit: int = 50,
        offset: int = 0,
        source: str | None = None,
        filters: ItemQuery | None = None,
    ) -> list[tuple[dict[str, Any], str]]:
        """Like :meth:`search_item_rows` but also returns a highlighted snippet.

        ``[`` / ``]`` mark matched terms. The snippet comes from whichever column matched best,
        so title-only and id-only matches get one too.

        The index stems the query as well as the text, so a typed prefix such as ``pay`` becomes
        ``pai`` and misses ``payment``. When the first page has room left, items whose title
        contains the text are appended after the ranked hits.
        """
        hits = await self._ranked_hits(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        if offset or len(hits) >= limit or not _fts_query(text):
            return hits
        found = {row["id"] for row, _ in hits}
        extra = await self._list_matching(
            text,
            limit=limit - len(hits),
            source=source,
            filters=filters,
            title_only=True,
            exclude_ids=found,
        )
        return [*hits, *((row, _mark_title(row["title"], text)) for row in extra)]

    async def _ranked_hits(
        self,
        text: str,
        *,
        limit: int,
        offset: int,
        source: str | None,
        filters: ItemQuery | None,
    ) -> list[tuple[dict[str, Any], str]]:
        sanitized = _fts_query(text)
        if not sanitized:
            rows = await self._list_matching(
                text, limit=limit, offset=offset, source=source, filters=filters
            )
            return [(r, "") for r in rows]
        conn = self._require_conn()
        sql = (
            "SELECT items.*, snippet(items_search, -1, char(2), char(3), '\u2026', 12) AS _snippet "
            "FROM items_search JOIN items ON items.rowid = items_search.rowid "
            "WHERE items_search MATCH ? AND items.is_placeholder = 0"
        )
        params: list[Any] = [sanitized]
        hidden, hidden_params = search_visibility_sql(filters, "items.", self._fence)
        for clause in hidden:
            sql += f" AND {clause}"
        params.extend(hidden_params)
        if source is not None:
            sql += " AND items.source = ?"
            params.append(source)
        if filters is not None:
            extra, extra_params = search_filters_sql(filters, "items.")
            for clause in extra:
                sql += f" AND {clause}"
            params.extend(extra_params)
        raw = text.strip().lower()
        sql += (
            " ORDER BY (lower(items.title) = ? OR lower(items.external_id) = ? "
            "OR lower(items.external_id) LIKE ?) DESC, "
            "ROUND(bm25(items_search, 5.0, 1.0, 8.0, 2.0, 1.0, 1.0) "
            "* CASE WHEN items.done = 0 THEN 1.25 ELSE 1.0 END "
            "- 0.5 / (1.0 + MAX(0.0, julianday('now') - julianday(items.updated_at)) / 30.0), 6), "
            "items.id "
            "LIMIT ? OFFSET ?"
        )
        params.extend([raw, raw, f"%#{raw.lstrip('#')}", limit, offset])
        try:
            async with conn.execute(sql, params) as cur:
                out: list[tuple[dict[str, Any], str]] = []
                async for row in cur:
                    d = dict(row)
                    snip = tidy_snippet(str(d.pop("_snippet", "") or ""))
                    out.append((d, snip))
                return out
        except sqlite3.OperationalError:
            # Search text is user content: log only its length and a short fingerprint.
            logger.warning(
                "fts_query_failed_falling_back",
                extra={"q_len": len(text), "q_hash": sha256(text.encode()).hexdigest()[:8]},
            )
        rows = await self._list_matching(
            text, limit=limit, offset=offset, source=source, filters=filters
        )
        return [(r, "") for r in rows]

    async def _list_matching(
        self,
        text: str,
        *,
        limit: int,
        source: str | None,
        offset: int = 0,
        filters: ItemQuery | None = None,
        title_only: bool = False,
        exclude_ids: Collection[str] = (),
    ) -> list[dict[str, Any]]:
        """Substring match (wildcards in user text escaped) or, with no text, filters only."""
        conn = self._require_conn()
        sql = "SELECT * FROM items WHERE is_placeholder = 0"
        hidden, params = search_visibility_sql(filters, fence=self._fence)
        for clause in hidden:
            sql += f" AND {clause}"
        if text.strip():
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            if title_only:
                sql += " AND title LIKE ? ESCAPE '\\'"
                params.append(like)
            else:
                sql += " AND (title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')"
                params += [like, like]
        if exclude_ids:
            sql += f" AND id NOT IN ({','.join('?' * len(exclude_ids))})"
            params.extend(exclude_ids)
        if source is not None:
            sql += " AND source = ?"
            params.append(source)
        if filters is not None:
            extra, extra_params = search_filters_sql(filters)
            for clause in extra:
                sql += f" AND {clause}"
            params.extend(extra_params)
        sql += " ORDER BY updated_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        async with conn.execute(sql, params) as cur:
            return [dict(row) async for row in cur]
