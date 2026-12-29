"""pending_migrations: ordered, skips applied versions, rejects badly named files."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.storage.migrations import migration_version, pending_migrations

SQLITE_MIGRATIONS = (
    Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "storage" / "sqlite" / "migrations"
)


def _make(tmp_path: Path, *names: str) -> Path:
    for n in names:
        (tmp_path / n).write_text("select 1;", encoding="utf-8")
    return tmp_path


def test_pending_migrations_are_ascending_by_version_not_by_name(tmp_path: Path) -> None:
    _make(tmp_path, "0010_late.sql", "0002_b.sql", "0001_a.sql")
    assert [v for v, _ in pending_migrations(tmp_path, set())] == [1, 2, 10]


def test_applied_versions_are_skipped(tmp_path: Path) -> None:
    _make(tmp_path, "0001_a.sql", "0002_b.sql", "0003_c.sql")
    assert [v for v, _ in pending_migrations(tmp_path, {1, 2})] == [3]


def test_nothing_pending_when_everything_is_applied(tmp_path: Path) -> None:
    _make(tmp_path, "0001_a.sql")
    assert pending_migrations(tmp_path, {1}) == []


def test_non_sql_files_are_ignored(tmp_path: Path) -> None:
    _make(tmp_path, "0001_a.sql")
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    assert len(pending_migrations(tmp_path, set())) == 1


def test_a_file_without_a_version_prefix_fails_loudly(tmp_path: Path) -> None:
    _make(tmp_path, "add_things.sql")
    with pytest.raises(ConfigError, match="version number"):
        pending_migrations(tmp_path, set())


def test_version_is_the_leading_number() -> None:
    assert migration_version(Path("0017_pinned_items.sql")) == 17


def test_a_database_a_newer_version_upgraded_is_refused(tmp_path: Path) -> None:
    """An older binary would run on a schema it does not know (Postgres reinstalls its own SQL
    functions over the newer ones on every open), so it refuses and says what to run."""
    directory = _make(tmp_path, "0001_a.sql", "0002_b.sql")
    with pytest.raises(ConfigError, match="schema version 3, newer than this NotesMCP knows"):
        pending_migrations(directory, {1, 2, 3})


@pytest.mark.parametrize("path", sorted(SQLITE_MIGRATIONS.glob("*.sql")), ids=lambda p: p.stem)
def test_no_sqlite_migration_has_having_without_group_by(path: Path) -> None:
    """SQLite takes that only from 3.39. Ubuntu 22.04, where the Linux app is built, has 3.37,
    and there a new database could not be created."""
    sql = re.sub(r"--[^\n]*", "", path.read_text(encoding="utf-8")).upper()
    for statement in sql.split(";"):
        assert "HAVING" not in statement or "GROUP BY" in statement, statement.strip()
