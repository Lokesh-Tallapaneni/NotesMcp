"""Unified-cache migrations are numbered NNNN_name.sql, once each, with no gaps from 0001."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from notesmcp.cache import unified
from notesmcp.core.errors import ConfigError
from notesmcp.storage.migrations import REBUILD_MARK, migration_version, pending_migrations

MIGRATIONS = unified._MIGRATIONS_DIR
_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def _sql_files() -> list[str]:
    return sorted(p.name for p in MIGRATIONS.glob("*.sql"))


def _numbers() -> list[int]:
    return [int(name[:4]) for name in _sql_files()]


def test_every_migration_is_named_nnnn_name_sql() -> None:
    assert [name for name in _sql_files() if not _NAME.match(name)] == []


def test_the_directory_holds_only_migrations() -> None:
    others = {p.name for p in MIGRATIONS.iterdir() if p.suffix != ".sql"} - {"__init__.py"}
    assert others == set()


def test_no_two_migrations_share_a_number() -> None:
    numbers = _numbers()
    assert sorted({n for n in numbers if numbers.count(n) > 1}) == []


def test_migration_numbers_have_no_gaps_from_0001() -> None:
    numbers = sorted(set(_numbers()))
    assert numbers == list(range(1, len(numbers) + 1))


def test_the_runner_refuses_a_duplicate_number(tmp_path: Path) -> None:
    for name in ("0001_initial.sql", "0002_a.sql", "0002_b.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"0002_a\.sql, 0002_b\.sql"):
        pending_migrations(tmp_path, applied=[1, 2])


def test_the_runner_refuses_a_migration_older_than_one_applied(tmp_path: Path) -> None:
    for name in ("0001_initial.sql", "0002_late.sql", "0003_newer.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"0002_late\.sql.*version 3"):
        pending_migrations(tmp_path, applied=[1, 3])


def test_a_duplicate_number_is_refused_on_a_fresh_database_too(tmp_path: Path) -> None:
    for name in ("0001_a.sql", "0001_b.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        pending_migrations(tmp_path, applied=[])


def test_newer_migrations_after_the_highest_applied_still_run(tmp_path: Path) -> None:
    for name in ("0001_initial.sql", "0002_a.sql", "0003_b.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    assert [v for v, _ in pending_migrations(tmp_path, applied=[1])] == [2, 3]


# Files from before the rebuild mark; 0069 keeps its rows by hand with TEMP copies.
_DROPS_BEFORE_THE_MARK = 79


def test_a_new_migration_that_drops_a_table_is_marked_as_a_rebuild() -> None:
    unmarked = [
        path.name
        for path in sorted(unified.UnifiedCache._MIGRATIONS_DIR.glob("*.sql"))
        if migration_version(path) > _DROPS_BEFORE_THE_MARK
        and re.search(r"\bDROP\s+TABLE\b", path.read_text(encoding="utf-8"), re.IGNORECASE)
        and not REBUILD_MARK.search(path.read_text(encoding="utf-8"))
    ]
    assert unmarked == []
