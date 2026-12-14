"""A database file as the removed standalone SQLite adapter left it, for repair tests."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from notesmcp.cache._host import CacheBase
from notesmcp.storage.sqlite.driver import SqliteDatabase


class StandaloneAppDatabase(CacheBase):
    """The schema the standalone SQLite adapter wrote, migrated by the same runner it used."""

    _BACKEND: ClassVar[str] = "sqlite"
    _MIGRATIONS_DIR: ClassVar[Path] = Path(__file__).parent / "data" / "legacy_standalone_sqlite"


async def make_standalone_app_database(path: Path) -> None:
    """Create ``path`` with the standalone adapter's schema and its ``_schema_version`` row."""
    legacy = StandaloneAppDatabase(database=SqliteDatabase(path, label="sqlite"))
    await legacy.open()
    await legacy.migrate()
    await legacy.close()
