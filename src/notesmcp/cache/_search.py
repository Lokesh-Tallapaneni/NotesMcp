"""Full-text index maintenance and ranked search."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Collection
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Any

from notesmcp.cache._item_numbers import NUMBER
from notesmcp.cache._protocols import writes
from notesmcp.cache._purge import ARCHIVED_AT
from notesmcp.cache._types import (
    FtsStatus,
    fold_function,
    instant,
    search_filters_sql,
    search_visibility_sql,
)
from notesmcp.core.errors import AdapterError
from notesmcp.core.models import ItemQuery, SearchSort
from notesmcp.storage.contract import SearchClause

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

logger = logging.getLogger(__name__)

_FTS_TOKEN = re.compile(r"[^\W_]+", flags=re.UNICODE)
# julianday('1970-01-01'): the day number the recency boost compares updated_at against.
_UNIX_EPOCH_JULIAN_DAY = 2440587.5

# The ORDER BY of a search sorted other than by rank; the id breaks ties so offsets page stably.
_SORT_SQL: dict[str, str] = {
    "updated": "items.updated_at DESC, items.id",
    # due_at keeps the offset the client sent, so its text is not in time order.
    "due": f"items.due_at IS NULL, {instant('items.due_at')}, items.id",
}


def _instant(value: object) -> float:
    """A stored time (an ISO string, or a datetime from Postgres) as a number to sort by."""
    when = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return (when if when.tzinfo else when.replace(tzinfo=UTC)).timestamp()


def _sort_key(row: dict[str, Any], sort: SearchSort) -> tuple[bool, float, str]:
    """The order of ``_SORT_SQL``, for hits merged in Python on a single page."""
    if sort == "updated":
        return False, -_instant(row["updated_at"]), str(row["id"])
    due = row.get("due_at")
    return due is None, _instant(due) if due is not None else 0.0, str(row["id"])


def _indexable(text: str) -> bool:
    """Whether ``text`` has a word the full-text index can match (else it is a plain filter)."""
    clauses = search_clauses(text)
    return bool(clauses) and not all(left_out for left_out, _ in clauses)


def _mark_title(title: str, text: str) -> str:
    """The title with the first occurrence of ``text`` wrapped in ``[`` / ``]``."""
    at = title.lower().find(text.strip().lower())
    if at < 0:
        return title
    end = at + len(text.strip())
    return f"{title[:at]}[{title[at:end]}]{title[end:]}"


_MAX_WORDS = 12
_OPERATORS = frozenset({"OR", "AND", "NOT"})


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


def search_clauses(text: str) -> list[SearchClause]:
    """The words a search requires, as the index reads them; [] when none can be indexed."""
    return parse_search(text, _FTS_TOKEN.findall)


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
        """Item rows vs documents in the search index."""
        db = self._db
        async with db.query("SELECT COUNT(*) AS n FROM items") as cur:
            items = int((await cur.fetchone())["n"])  # type: ignore[index]
        return FtsStatus(items=items, indexed=await db.search.indexed_count())

    @writes
    async def rebuild_fts(self) -> None:
        """Re-index every item from scratch (repairs drift between items and the index)."""
        await self._db.search.rebuild()

    @writes
    async def optimize_fts(self) -> None:
        """Keep the index compact as it grows (FTS5 merges segments; GIN needs nothing)."""
        await self._db.search.optimize()

    @writes
    async def optimize_planner_stats(self) -> None:
        """Let the query planner learn the data's shape (SQLite statistics; Postgres's autovacuum
        already keeps its own)."""
        await self._db.refresh_planner_stats()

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

        The backend's full-text index (``db.search``) matches each user word as a prefix, passed
        as a bound value so query syntax cannot be injected. Exact id / title matches rank first,
        then the index's relevance (title and ids weighted up) with a boost for open and recently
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
        sort: SearchSort = "best",
    ) -> list[tuple[dict[str, Any], str]]:
        """Like :meth:`search_item_rows` but also returns a highlighted snippet.

        ``[`` / ``]`` mark matched terms. The snippet comes from whichever column matched best,
        so title-only and id-only matches get one too.

        The index stems the query as well as the text, so a typed prefix such as ``pay`` becomes
        ``pai`` and misses ``payment``. Items whose title contains the text are added: under
        ``best`` after the ranked hits when the first page has room left (rank and a title
        match do not compare); under another ``sort`` both kinds form one ordered sequence.
        """
        if sort != "best" and _indexable(text):
            return await self._sorted_hits(
                text, limit=limit, offset=offset, source=source, filters=filters, sort=sort
            )
        hits = await self._ranked_hits(
            text, limit=limit, offset=offset, source=source, filters=filters, sort=sort
        )
        if offset or len(hits) >= limit or not search_clauses(text):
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

    async def _sorted_hits(
        self,
        text: str,
        *,
        limit: int,
        offset: int,
        source: str | None,
        filters: ItemQuery | None,
        sort: SearchSort,
    ) -> list[tuple[dict[str, Any], str]]:
        """One page of index and title hits merged under ``sort``.

        Each source gives its first ``offset + limit`` rows in that order: any row of the merged
        first ``offset + limit`` is among those of its own source, so pages follow one sequence.
        """
        window = offset + limit
        hits = await self._ranked_hits(
            text, limit=window, offset=0, source=source, filters=filters, sort=sort
        )
        found = {row["id"] for row, _ in hits}
        titles = await self._list_matching(
            text, limit=window, source=source, filters=filters, title_only=True, sort=sort
        )
        merged = [
            *hits,
            *((row, _mark_title(row["title"], text)) for row in titles if row["id"] not in found),
        ]
        merged.sort(key=lambda pair: _sort_key(pair[0], sort))
        return merged[offset:window]

    async def _ranked_hits(
        self,
        text: str,
        *,
        limit: int,
        offset: int,
        source: str | None,
        filters: ItemQuery | None,
        sort: SearchSort = "best",
    ) -> list[tuple[dict[str, Any], str]]:
        clauses = search_clauses(text)
        if not clauses or all(left_out for left_out, _ in clauses):
            rows = await self._list_matching(
                text, limit=limit, offset=offset, source=source, filters=filters, sort=sort
            )
            return [(r, "") for r in rows]
        db = self._db
        match = db.search.match(clauses)
        sql = (
            f"SELECT items.*, {ARCHIVED_AT}, {NUMBER}, {match.snippet} AS _snippet "
            f"FROM items {match.joins} "
            f"WHERE {match.where} AND items.is_placeholder = 0"
        )
        params: list[Any] = list(match.params)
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
        today = datetime.now(UTC).timestamp() / 86400.0 + _UNIX_EPOCH_JULIAN_DAY
        if sort != "best":
            sql += f" ORDER BY {_SORT_SQL[sort]} LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        # Open items weigh 25% more; an item updated today gains up to 0.5, fading over months.
        else:
            sql += (
                " ORDER BY (lower(items.title) = ? OR lower(items.external_id) = ? "
                "OR lower(items.external_id) LIKE ?) DESC, "
                f"ROUND(CAST(({match.rank}) * CASE WHEN items.done = 0 THEN 1.25 ELSE 1.0 END "
                "- 0.5 / (1.0 + (CASE WHEN ? > julianday(items.updated_at) "
                "THEN ? - julianday(items.updated_at) ELSE 0.0 END) / 30.0) "
                "AS NUMERIC), 6), "
                "items.id "
                "LIMIT ? OFFSET ?"
            )
            params.extend([raw, raw, f"%#{raw.lstrip('#')}", today, today, limit, offset])
        try:
            async with db.query(sql, params) as cur:
                out: list[tuple[dict[str, Any], str]] = []
                async for row in cur:
                    d = dict(row)
                    snip = tidy_snippet(str(d.pop("_snippet", "") or ""))
                    out.append((d, snip))
                return out
        except AdapterError:
            # Search text is user content: log only its length and a short fingerprint.
            logger.warning(
                "fts_query_failed_falling_back",
                extra={"q_len": len(text), "q_hash": sha256(text.encode()).hexdigest()[:8]},
            )
        rows = await self._list_matching(
            text, limit=limit, offset=offset, source=source, filters=filters, sort=sort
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
        sort: SearchSort = "best",
    ) -> list[dict[str, Any]]:
        """Substring match (wildcards in user text escaped) or, with no text, filters only."""
        db = self._db
        sql = f"SELECT *, {ARCHIVED_AT}, {NUMBER} FROM items WHERE is_placeholder = 0"
        hidden, params = search_visibility_sql(filters, fence=self._fence)
        for clause in hidden:
            sql += f" AND {clause}"
        if text.strip():
            escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            # Postgres's LIKE is case-sensitive, so both sides are folded: by the built-in lower()
            # for ASCII text (no per-row Python call on SQLite), else by ulower() everywhere.
            fold = fold_function(text)
            if title_only:
                narrowed = db.search.title_candidates(text) if fold == "lower" else None
                if narrowed is not None:
                    sql += f" AND {narrowed[0]}"
                    params.extend(narrowed[1])
                sql += f" AND {fold}(title) LIKE {fold}(?) ESCAPE '\\'"
                params.append(like)
            else:
                sql += (
                    f" AND ({fold}(title) LIKE {fold}(?) ESCAPE '\\' "
                    f"OR {fold}(body) LIKE {fold}(?) ESCAPE '\\')"
                )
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
        order = "updated_at DESC, id" if sort == "best" else _SORT_SQL[sort].replace("items.", "")
        sql += f" ORDER BY {order} LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        async with db.query(sql, params) as cur:
            return [dict(row) async for row in cur]
