from collections.abc import Generator
from pathlib import Path

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from tests.adapters._conformance import ConformanceTests


class TestSQLiteConformance(ConformanceTests):
    @pytest.fixture
    def adapter(self, tmp_path: Path) -> Generator[SQLiteAdapter, None, None]:
        a = SQLiteAdapter(path=tmp_path / "notes.db")
        a.open()
        a.migrate()
        yield a
        a.close()
