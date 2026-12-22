"""Two processes on one SQLite file: a write held up past the wait is busy and can be retried."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.core.errors import DatabaseBusyError
from notesmcp.storage.sqlite.driver import SqliteDatabase


async def test_a_write_held_up_by_another_connection_is_busy_and_retryable(
    tmp_path: Path,
) -> None:
    path = tmp_path / "shared.db"
    # Two drivers on one file, as the web server and a stdio MCP session are.
    web, stdio = (SqliteDatabase(path, busy_timeout_ms=100) for _ in range(2))
    await web.open()
    await stdio.open()
    try:
        await web.execute("CREATE TABLE t (x INTEGER)")
        async with web.transaction():
            await web.execute("INSERT INTO t VALUES (1)")
            with pytest.raises(DatabaseBusyError) as raised:
                await stdio.execute("INSERT INTO t VALUES (2)")
        assert raised.value.code == "database_busy" and raised.value.retry_after > 0
        assert "busy with another NotesMCP process" in str(raised.value)
        await stdio.execute("INSERT INTO t VALUES (2)")  # free again once the block ends
        assert [r[0] for r in await stdio.fetch_all("SELECT x FROM t ORDER BY x")] == [1, 2]
    finally:
        await stdio.close()
        await web.close()
