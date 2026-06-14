from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter

pytestmark = pytest.mark.asyncio


async def test_sqlite_backend_info_uses_basename(tmp_path: Path) -> None:
    db = tmp_path / "notes.db"
    a = SQLiteAdapter(path=db)
    await a.open()
    await a.migrate()
    try:
        info = await a.backend_info()
    finally:
        await a.close()
    assert info == {
        "backend": "sqlite",
        "identity": {"path": "notes.db"},
        "is_remote": False,
    }
