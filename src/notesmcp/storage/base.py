"""Blocks, savepoints, the write lock and lent readers, shared by every driver.

A driver supplies how to connect and how to run one statement on a connection of its kind; this
base decides which connection a call runs on. A file database keeps one long-lived writer behind
a lock, so other tasks' writes never join an open block or are undone by its rollback, and lends
each top-level read a reader of its own, so another request's cursor that is still fetching can
never pin the snapshot that read sees.
"""

from __future__ import annotations

import asyncio
import inspect
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from typing import Any, ClassVar, Final, Generic, Self, TypeVar

from notesmcp.core.errors import AdapterError
from notesmcp.storage.contract import Backend, Cursor, Params, Row

C = TypeVar("C")
T = TypeVar("T")


class TransactionBlock(Generic[C]):
    """One open ``transaction()`` block: its connection and the callbacks to run after COMMIT."""

    __slots__ = ("_on_commit", "conn", "ended", "owner")

    def __init__(self, owner: object, conn: C) -> None:
        self.owner = owner
        self.conn = conn
        self.ended = False
        self._on_commit: list[Callable[[], object]] = []

    def on_commit(self, callback: Callable[[], object]) -> None:
        """Run ``callback`` once the block has committed; it is dropped if the block rolls back."""
        self._on_commit.append(callback)

    def callback_mark(self) -> int:
        return len(self._on_commit)

    def drop_callbacks_after(self, mark: int) -> None:
        del self._on_commit[mark:]

    def run_commit_callbacks(self) -> list[Awaitable[object]]:
        """Run each callback; the awaitables the async ones return, for the block to await."""
        callbacks, self._on_commit = self._on_commit, []
        pending: list[Awaitable[object]] = []
        for callback in callbacks:
            result = callback()
            if inspect.isawaitable(result):
                pending.append(result)
        return pending


_active_transaction: ContextVar[TransactionBlock[Any] | None] = ContextVar(
    "notesmcp_transaction", default=None
)
# The reader lent to the current task's reads, with the database that lent it.
_active_reader: ContextVar[tuple[object, Any] | None] = ContextVar("notesmcp_reader", default=None)


# How long a read waits for a free reader before it fails, as the Postgres pool does.
READER_WAIT_S: Final[float] = 10.0


class ReaderPool(Generic[C]):
    """Reader connections lent out one per top-level read and handed back when it ends.

    A read waits at most ``wait_s`` for one, so readers held by something stuck turn into an
    error the caller sees instead of every read in the app hanging behind them.
    """

    def __init__(self, conns: list[C], *, label: str, wait_s: float = READER_WAIT_S) -> None:
        self.all = conns
        self._label = label
        self._wait_s = wait_s
        self._idle: asyncio.Queue[C] = asyncio.Queue()
        for conn in conns:
            self._idle.put_nowait(conn)

    @asynccontextmanager
    async def lend(self) -> AsyncIterator[C]:
        try:
            async with asyncio.timeout(self._wait_s):
                conn = await self._idle.get()
        except TimeoutError:
            raise AdapterError(
                backend=self._label,
                message=f"all {len(self.all)} read connections stayed busy for "
                f"{self._wait_s:.0f} s",
            ) from None
        try:
            yield conn
        finally:
            self._idle.put_nowait(conn)


class DriverBase(ABC, Generic[C]):
    """The ``Database`` contract over a driver's raw connections of type ``C``."""

    backend: ClassVar[Backend]
    # Opens a block that takes the write lock at once, so it never fails half way on a busy file.
    _BEGIN: ClassVar[str] = "BEGIN"

    def __init__(self, *, label: str, not_open_message: str = "database not opened") -> None:
        self.label = label
        self._not_open_message = not_open_message
        self._shared: C | None = None
        self._writer: C | None = None
        self._readers: ReaderPool[C] | None = None
        self._tx_lock = asyncio.Lock()
        self._schema_ceiling: int | None = None

    def expect_schema_at_most(self, version: int) -> None:
        self._schema_ceiling = version

    # --- what a driver supplies -------------------------------------------------------------

    @abstractmethod
    async def _connect(self) -> C: ...

    @abstractmethod
    async def _disconnect(self, conn: C) -> None: ...

    @abstractmethod
    def _reader_count(self) -> int:
        """Reader connections to open; 0 runs everything on one shared connection."""

    @abstractmethod
    async def _run(self, conn: C, sql: str, params: Params) -> int: ...

    @abstractmethod
    async def _run_many(self, conn: C, sql: str, rows: Iterable[Params]) -> int: ...

    @abstractmethod
    async def _fetch(self, conn: C, sql: str, params: Params, *, one: bool) -> list[Row]: ...

    @abstractmethod
    def _iterate(self, conn: C, sql: str, params: Params) -> AsyncIterator[Row]: ...

    @abstractmethod
    def _query(self, conn: C, sql: str, params: Params) -> AbstractAsyncContextManager[Cursor]: ...

    @abstractmethod
    def _split_script(self, sql: str) -> list[str]: ...

    # --- lifecycle ---------------------------------------------------------------------------

    async def open(self) -> None:
        self._shared = await self._connect()
        readers = self._reader_count()
        if readers:
            self._writer = await self._connect()
            self._readers = ReaderPool(
                [await self._connect() for _ in range(readers)], label=self.label
            )

    async def close(self) -> None:
        if self._readers is not None:
            for conn in self._readers.all:
                await self._disconnect(conn)
            self._readers = None
        if self._writer is not None:
            await self._disconnect(self._writer)
            self._writer = None
        if self._shared is not None:
            await self._disconnect(self._shared)
            self._shared = None

    @property
    def is_open(self) -> bool:
        return self._shared is not None

    def connection(self) -> C:
        """The raw connection a call from this task runs on now."""
        block = self.current_block()
        if block is not None:
            return block.conn
        lent = _active_reader.get()
        if lent is not None and lent[0] is self:
            return lent[1]  # type: ignore[no-any-return]
        if self._shared is None:
            raise AdapterError(backend=self.label, message=self._not_open_message)
        return self._shared

    # --- statements --------------------------------------------------------------------------

    async def execute(self, sql: str, params: Params = ()) -> int:
        return await self._run(self.connection(), sql, params)

    async def executemany(self, sql: str, rows: Iterable[Params]) -> int:
        return await self._run_many(self.connection(), sql, rows)

    async def fetch_all(self, sql: str, params: Params = ()) -> list[Row]:
        return await self._fetch(self.connection(), sql, params, one=False)

    async def fetch_one(self, sql: str, params: Params = ()) -> Row | None:
        rows = await self._fetch(self.connection(), sql, params, one=True)
        return rows[0] if rows else None

    def stream(self, sql: str, params: Params = ()) -> AsyncIterator[Row]:
        return self._iterate(self.connection(), sql, params)

    def query(self, sql: str, params: Params = ()) -> AbstractAsyncContextManager[Cursor]:
        return self._query(self.connection(), sql, params)

    async def run_script(self, sql: str) -> None:
        conn = self.connection()
        for statement in self._split_script(sql):
            await self._run(conn, statement, ())

    # --- blocks ------------------------------------------------------------------------------

    def current_block(self) -> TransactionBlock[C] | None:
        """The live block of this database in the current task, if any."""
        block = _active_transaction.get()
        if block is None or block.owner is not self or block.ended:
            return None
        return block

    def in_transaction(self) -> bool:
        """A block is open in this task and the database still holds it (an error can end it)."""
        block = self.current_block()
        return block is not None and self._conn_in_transaction(block.conn)

    @asynccontextmanager
    async def transaction(self, *, commit: bool = True) -> AsyncIterator[Self]:
        async with self.raw_block(commit=commit):
            yield self

    @asynccontextmanager
    async def raw_block(self, *, commit: bool = True) -> AsyncIterator[C]:
        """``transaction()`` yielding the raw connection, for code not yet on the contract.

        A block opened inside another in the same task is a SAVEPOINT of the outer one: its
        rollback undoes only its own statements, and nothing lands before the outer COMMIT. A
        task started inside the block must not outlive it: once the block ends it falls back to
        the shared connection. ``:memory:`` has one connection only, so there other tasks'
        writes are not isolated.
        """
        outer = self.current_block()
        if outer is not None:
            async with self._savepoint(outer, commit=commit) as conn:
                yield conn
            return
        async with self._tx_lock:
            conn = await self._writer_ready()
            block = TransactionBlock(self, conn)
            token = _active_transaction.set(block)
            interrupted: asyncio.CancelledError | None = None
            try:
                try:
                    await self._run_to_completion(conn, self._BEGIN)
                    yield conn
                except BaseException:
                    if self._conn_in_transaction(conn):
                        await self._run_to_completion(conn, "ROLLBACK")
                    raise
                try:
                    await self._run_to_completion(conn, "COMMIT" if commit else "ROLLBACK")
                except asyncio.CancelledError as e:
                    # The statement finished (see _run_to_completion): the block is committed,
                    # so what waits for its commit still runs before the cancel goes on.
                    interrupted = e
            finally:
                block.ended = True
                _active_transaction.reset(token)
            announced = block.run_commit_callbacks() if commit else []
        # Outside the lock, so a callback may write in its own block. A committed write's
        # callbacks (body hooks, announcements) finish even when the caller is cancelled
        # meanwhile; the cancel is raised once they have.
        if announced:
            running = asyncio.ensure_future(asyncio.gather(*announced))
            while not running.done():
                try:
                    await asyncio.shield(running)
                except asyncio.CancelledError as e:
                    interrupted = e
            running.result()
        if interrupted is not None:
            raise interrupted

    @abstractmethod
    def _conn_in_transaction(self, conn: C) -> bool: ...

    def is_writable(self) -> bool:
        """Every driver accepts writes unless it says otherwise (a Postgres handoff)."""
        return True

    def ensure_accepts_writes(self) -> None:
        """Every driver accepts writes unless it says otherwise (a Postgres handoff)."""

    @asynccontextmanager
    async def claim_write(self) -> AsyncIterator[None]:
        """Nothing to wait for unless the driver hands its database over (Postgres)."""
        yield

    def claim_write_for(self, work: Awaitable[T]) -> Awaitable[T]:
        return work

    def get_ownership_epoch(self) -> int:
        return 0

    async def wait_until_abandoned(self) -> None:
        await asyncio.Event().wait()  # no handoff here: never

    async def _writer_ready(self) -> C:
        """The connection a new block runs on, called under the write lock."""
        return self._writer if self._writer is not None else self.connection()

    @asynccontextmanager
    async def _savepoint(self, block: TransactionBlock[C], *, commit: bool) -> AsyncIterator[C]:
        conn = block.conn
        mark = block.callback_mark()
        await self._run_to_completion(conn, "SAVEPOINT nested")
        try:
            yield conn
        except BaseException:
            await self._run_to_completion(conn, "ROLLBACK TO SAVEPOINT nested")
            await self._run_to_completion(conn, "RELEASE SAVEPOINT nested")
            block.drop_callbacks_after(mark)
            raise
        if not commit:
            await self._run_to_completion(conn, "ROLLBACK TO SAVEPOINT nested")
            block.drop_callbacks_after(mark)
        await self._run_to_completion(conn, "RELEASE SAVEPOINT nested")

    async def _run_to_completion(self, conn: C, statement: str) -> None:
        # The statement finishes even if we are cancelled, so the long-lived writer is never
        # left inside a transaction nobody will end. However many cancels arrive: at shutdown a
        # task is cancelled and then its parent (gather, wait_for) cancels it again, and an
        # unshielded wait would give up on a BEGIN the driver still runs, leaving it open.
        step = asyncio.ensure_future(self._run(conn, statement, ()))
        interrupted: asyncio.CancelledError | None = None
        while not step.done():
            try:
                await asyncio.shield(step)
            except asyncio.CancelledError as e:
                interrupted = e
        if interrupted is not None:
            step.result()  # the statement's own error comes first
            raise interrupted
        step.result()

    async def defer_until_commit(self, callback: Callable[[], Awaitable[object] | object]) -> None:
        block = self.current_block()
        if block is not None:
            block.on_commit(callback)
            return
        result = callback()
        if inspect.isawaitable(result):
            await result

    # --- reads -------------------------------------------------------------------------------

    def _lends_readers(self) -> bool:
        return self._readers is not None

    def _lend_reader(self) -> AbstractAsyncContextManager[C]:
        """A reader of its own for one top-level read, handed back when it ends."""
        if self._readers is None:
            raise AdapterError(backend=self.label, message=self._not_open_message)
        return self._readers.lend()

    @asynccontextmanager
    async def reading(self) -> AsyncIterator[None]:
        lent = _active_reader.get()
        if (
            not self._lends_readers()
            or self.current_block() is not None
            or (lent is not None and lent[0] is self)
        ):
            yield
            return
        async with self._lend_reader() as conn:
            token = _active_reader.set((self, conn))
            try:
                yield
            finally:
                _active_reader.reset(token)


__all__ = ["DriverBase", "ReaderPool", "TransactionBlock"]
