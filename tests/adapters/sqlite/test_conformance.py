from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from tests.adapters._conformance import ConformanceTests


class TestSQLiteConformance(ConformanceTests):
    @pytest_asyncio.fixture
    async def adapter(self, tmp_path: Path) -> AsyncIterator[SQLiteAdapter]:
        a = SQLiteAdapter(path=tmp_path / "notes.db")
        await a.open()
        await a.migrate()
        yield a
        await a.close()
