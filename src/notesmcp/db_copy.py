"""``notesmcp db copy``: move all data to another database, then say what to set next."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from contextlib import AsyncExitStack
from pathlib import Path

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, ValidationError
from notesmcp.desktop.instance import LOCK_FILE, InstanceLock
from notesmcp.storage.contract import Backend
from notesmcp.storage.copy import CopyReport, copy_database
from notesmcp.storage.file_lock import FileLock
from notesmcp.storage.sqlite.driver import BACKGROUND_LOCK_SUFFIX
from notesmcp.storage.url import DatabaseUrl, describe, parse_database_url, redacted

logger = logging.getLogger(__name__)


async def run_db_copy(
    *,
    target: str,
    source: str | None,
    force: bool,
    settings: Settings,
    ask: Callable[[str], str],
    out: Callable[[str], None],
) -> int:
    """Copy ``source`` (default: the configured database) to ``target``; 0 when every count matches.

    Both databases must be free: a desktop app on a SQLite file, or any server on a Postgres
    database (it holds the write lock), stops the copy before anything is written.
    """
    from_url = parse_database_url(source) if source else settings.database()
    to_url = parse_database_url(target)
    if _same(from_url, to_url):
        raise ValidationError(
            field="target", reason="The target is the same database as the source."
        )

    def confirm(rows: int) -> bool:
        noun = "row" if rows == 1 else "rows"
        try:
            answer = ask(
                f"Delete the {rows} {noun} {describe(to_url)} holds and copy over it? [y/N] "
            )
        except EOFError:
            return False
        return answer.strip().lower() in ("y", "yes")

    async with AsyncExitStack() as stack:
        for url in (from_url, to_url):
            if url.backend is Backend.SQLITE and url.path is not None:
                lock = _free_folder(url.path)
                if lock is not None:
                    stack.callback(lock.release)
        if to_url.backend is Backend.SQLITE and to_url.path is not None:
            stack.callback(_free_of_servers(to_url.path).release)
        source_cache = await _opened(stack, from_url)
        target_cache = await _opened(stack, to_url)
        await target_cache.migrate()
        out(f"Copying {describe(from_url)} to {describe(to_url)}")
        started = time.monotonic()
        report = await copy_database(
            source_cache._db,
            target_cache._db,
            force=force,
            confirm=confirm,
            on_table=lambda name, rows: out(f"  {name}: {_rows(rows)}") if rows else None,
        )
    _print_report(report, out, seconds=time.monotonic() - started)
    if not report.ok:
        return 1
    out(f"Next, point NotesMCP at the copy: NOTESMCP_DATABASE_URL={redacted(to_url)}")
    folder = settings.attachments_path
    if folder is not None and folder.exists():
        out(f"Attachments are files and were not copied: move {folder} ({_size(folder)}) too.")
    if settings.agent_state_root.is_dir():
        # Without them a conversation cannot go on, and starts again without its memory.
        out(
            f"So were the agents' conversation files: if the copy is in another folder, move "
            f"{settings.agent_state_root} beside it before you start the server."
        )
    return 0


def _same(a: DatabaseUrl, b: DatabaseUrl) -> bool:
    if a.backend is not b.backend:
        return False
    if a.path is not None and b.path is not None:
        return a.path.resolve() == b.path.resolve()
    return (a.host, a.dbname) == (b.host, b.dbname)


def _free_folder(path: Path) -> InstanceLock | None:
    """Hold the desktop app's lock for the folder, or stop when the app is running there."""
    folder = path.parent
    if not (folder / LOCK_FILE).exists():
        return None
    lock = InstanceLock.acquire(folder)
    if lock is None:
        raise ConfigError(f"the NotesMCP app is running on {path}; quit it, then copy again")
    return lock


def _free_of_servers(path: Path) -> FileLock:
    """Hold the background-work lock of the target file, or stop when a server is running on it.

    The server running a file's timed syncs and jobs (web, the app, or a stdio session) holds
    this lock from its first tick, so a copy over a live database is refused before anything is
    written; holding it keeps a server that starts meanwhile from running that work.
    """
    lock = FileLock.acquire(Path(f"{path}{BACKGROUND_LOCK_SUFFIX}"))
    if lock is None:
        raise ConfigError(f"a NotesMCP server is running on {path}; stop it, then copy again")
    return lock


async def _opened(stack: AsyncExitStack, url: DatabaseUrl) -> UnifiedCache:
    cache = UnifiedCache.open_url(url)
    await cache.open()
    stack.push_async_callback(cache.close)
    return cache


def _print_report(report: CopyReport, out: Callable[[str], None], *, seconds: float) -> None:
    # Empty tables that match say nothing; a mismatch always shows.
    shown = [t for t in report.tables if t[1] or t[2]]
    width = max((len(name) for name, _, _ in shown), default=5)
    out(f"{'table':<{width}}  {'source':>8}  {'target':>8}")
    for name, have, copied in shown:
        mark = "" if have == copied else "  <- differs"
        out(f"{name:<{width}}  {have:>8}  {copied:>8}{mark}")
    if len(shown) < len(report.tables):
        out(f"({len(report.tables) - len(shown)} more tables are empty on both sides)")
    if report.invalid_json:
        rows = ", ".join(f"{table} {key}" for table, key in report.invalid_json[:10])
        more = len(report.invalid_json) - 10
        out(
            f"{len(report.invalid_json)} rows hold JSON that does not parse; they were copied as "
            f"they are: {rows}" + (f" and {more} more" if more > 0 else "")
        )
    total = sum(copied for _, _, copied in report.tables)
    if report.ok:
        out(
            f"Copied {_rows(total)} in {len(report.tables)} tables in {seconds:.1f} s; every "
            "count matches."
        )
    else:
        differ = [name for name, have, copied in report.tables if have != copied]
        out(
            f"The counts differ for {', '.join(differ)}: the copy is not complete. Find the cause, "
            "then copy again with --force."
        )


def _rows(n: int) -> str:
    return f"{n} row" if n == 1 else f"{n} rows"


def _size(folder: Path) -> str:
    total = float(sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()))
    for unit in ("bytes", "KB", "MB", "GB"):
        if total < 1024 or unit == "GB":
            return f"{total:.0f} {unit}" if unit == "bytes" else f"{total:.1f} {unit}"
        total /= 1024
    return f"{total:.1f} GB"


__all__ = ["run_db_copy"]
