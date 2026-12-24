"""The contract between the cache and a database driver.

The cache writes SQL once with ``?`` or ``:name`` markers; a driver runs it on its backend, keeps
one writer behind a lock, lends each read a connection of its own, and turns a nested block into
a savepoint of the outer one.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, TypeVar

T = TypeVar("T")

Params = Sequence[Any] | Mapping[str, Any]


class Backend(StrEnum):
    SQLITE = "sqlite"
    POSTGRES = "postgres"


class Row(Protocol):
    """A result row read by position (``row[0]``), by name (``row["id"]``) or as ``dict(row)``."""

    def __getitem__(self, key: int | str, /) -> Any: ...

    def keys(self) -> Iterable[str]: ...


class Cursor(Protocol):
    """The open result of ``Database.query``: fetch rows one at a time, all, or by iterating."""

    async def fetchone(self) -> Row | None: ...

    async def fetchall(self) -> list[Row]: ...

    def __aiter__(self) -> AsyncIterator[Row]: ...


# One search clause: left out (NOT)?, then its alternatives (OR), each a list of required words.
SearchClause = tuple[bool, list[list[str]]]


def is_whole_word_only(word: str) -> bool:
    """A word of one ASCII letter or digit, matched as a whole word, never as a prefix.

    As a prefix it would expand over every indexed word starting with it (about half a second per
    keystroke on 600 items); one CJK character stays a prefix, since it starts real words.
    """
    return len(word) == 1 and word.isascii() and word.isalnum()


@dataclass(frozen=True, slots=True)
class SearchMatch:
    """What a ranked search over ``items`` (unaliased) adds to its query on this backend.

    ``joins`` follows ``FROM items``; ``where`` is the match condition; ``params`` fill the
    placeholders of ``joins`` then ``where``. ``rank`` sorts best first (lower is better), and
    ``snippet`` is a short text with the hits wrapped in ``\x02`` / ``\x03``.
    """

    joins: str
    where: str
    params: tuple[Any, ...]
    rank: str
    snippet: str


class SearchIndex(Protocol):
    """The full-text index over items: the one feature each backend implements its own way."""

    def match(self, clauses: list[SearchClause]) -> SearchMatch:
        """Items holding every required word (each a prefix), honouring OR and NOT."""
        ...

    def phrase(self, words: list[str]) -> SearchMatch:
        """Candidates whose text holds ``words`` next to each other, in order.

        A narrowing step, not an answer: SQLite looks in the body only, Postgres in the whole
        search document (title, tags and project too), so the caller checks the text itself.
        Ranking differs as well (bm25 against ts_rank); never depend on the order across backends.
        """
        ...

    def title_candidates(self, text: str) -> tuple[str, tuple[Any, ...]] | None:
        """A clause on ``items`` keeping the rows whose title may contain ``text``, or None.

        A narrowing step for a substring search through a trigram index: the caller still checks
        the title itself. None when the backend's own ``lower(title) LIKE`` already uses an index
        or the text cannot narrow (too short, wildcards, not ASCII).
        """
        ...

    async def rebuild(self) -> None:
        """Index every item again from scratch, inside the caller's block."""
        ...

    async def optimize(self) -> None: ...

    async def indexed_count(self) -> int: ...

    async def reindex_tag_items(self, tag_id: str) -> None:
        """Index again every item carrying ``tag_id`` (the tag was renamed or merged)."""
        ...


class Database(Protocol):
    """One database: statements, blocks, reads and lifecycle, the same on every backend."""

    @property
    def backend(self) -> Backend: ...

    async def open(self) -> None: ...

    async def close(self) -> None: ...

    async def execute(self, sql: str, params: Params = ()) -> int:
        """Run one statement; the number of rows it changed."""
        ...

    async def executemany(self, sql: str, rows: Iterable[Params]) -> int: ...

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]: ...

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None: ...

    def stream(self, sql: str, params: Params = ()) -> AsyncIterator[Row]: ...

    def query(self, sql: str, params: Params = ()) -> AbstractAsyncContextManager[Cursor]:
        """An open result, closed when the block ends."""
        ...

    def transaction(self, *, commit: bool = True) -> AbstractAsyncContextManager[Database]:
        """All the block's statements land or none do; inside another block, a savepoint."""
        ...

    def reading(self) -> AbstractAsyncContextManager[None]:
        """Lend this task's reads a connection of their own, unless it is inside a block."""
        ...

    async def defer_until_commit(self, callback: Callable[[], Awaitable[object] | object]) -> None:
        """Run ``callback`` now, or after the open block commits (never after a rollback)."""
        ...

    def in_transaction(self) -> bool:
        """Whether the current task is inside a block of this database."""
        ...

    async def run_script(self, sql: str) -> None:
        """One migration file's statements, in the caller's block."""
        ...

    def read_snapshot(self) -> AbstractAsyncContextManager[Database]:
        """A read-only view of the database frozen at one moment, on a connection of its own."""
        ...

    async def backup_to(self, dest: Path) -> None:
        """A consistent copy of the database written to ``dest`` (never overwrites)."""
        ...

    @property
    def search(self) -> SearchIndex: ...

    def index_hint(self, index: str) -> str:
        """The clause that makes the planner read a joined table through ``index``, written
        right after the table and its alias; empty where the planner takes no such hint."""
        ...

    def migration_block(self, *, rebuild: bool) -> AbstractAsyncContextManager[Database]:
        """A block for one migration file and its version row, with no statement time limit.

        ``rebuild`` (a file marked ``-- rebuild``) lets it drop and recreate a table without the
        drop cascading into child rows; every reference must still hold when it commits.
        """
        ...

    def expect_schema_at_most(self, version: int) -> None:
        """Refuse at open a database whose schema is newer than ``version`` (set before open).

        Postgres checks it before reinstalling its SQL functions, so a refused open changes
        nothing; SQLite registers its functions per connection and changes no file at open.
        """
        ...

    async def backup_before_migrate(self, target_version: int) -> str | None:
        """Copy the data aside before a schema upgrade; where it went, or None when not kept."""
        ...

    async def refresh_planner_stats(self) -> None:
        """Let the query planner learn the data's shape, run inside a write block."""
        ...

    def claim_background_work(self) -> bool:
        """Whether this process runs the timed syncs and scheduled jobs for this database.

        One process does at a time, so stdio sessions and a web server on the same database do
        not each call the providers and run the jobs. Never blocks; asked again on every tick,
        so another process takes over when the one doing the work ends.
        """
        ...

    def is_writable(self) -> bool:
        """Whether this server may change the database (False once it handed it over)."""
        ...

    def ensure_accepts_writes(self) -> None:
        """Raise ``DatabaseBusyError`` while this server must change nothing, here or remotely.

        A Postgres server handing the database over to its replacement refuses writes, and a
        write to a provider must be refused before it is sent, not after it landed.
        """
        ...

    def claim_write(self) -> AbstractAsyncContextManager[None]:
        """Around a write that reaches a provider and records the result here.

        A server handing the database over refuses new ones (``DatabaseBusyError``) and waits for
        the running ones, so a provider change is never left without its record.
        """
        ...

    def get_ownership_epoch(self) -> int:
        """A number that changes when this server hands its database over.

        What was cached from the database before (a verified API key) is not trusted after it.
        """
        ...

    async def wait_until_abandoned(self) -> None:
        """Return once this server handed its database over and the replacement went away
        without it. The server never takes it back (what it holds in memory may be stale); it
        exits so the host starts it again. Never returns where there is no handoff."""
        ...

    def claim_write_for(self, work: Awaitable[T]) -> Awaitable[T]:
        """``work`` (a follow-up a write starts, which may outlive it) counted as a write in
        flight from now until it ends, so a handoff waits for it instead of refusing it."""
        ...


__all__ = [
    "Backend",
    "Cursor",
    "Database",
    "Params",
    "Row",
    "SearchClause",
    "SearchIndex",
    "SearchMatch",
    "is_whole_word_only",
]
