"""Unified-cache migrations are numbered NNNN_name.sql, once each, with no gaps from 0001."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from notesmcp.adapters._migrations import pending_migrations
from notesmcp.cache import unified
from notesmcp.core.errors import ConfigError

MIGRATIONS = Path(unified.__file__).with_name("migrations")
_NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")
PHASE_3B = pytest.mark.xfail(
    strict=True, reason="flips in phase 3b: the runner refuses bad numbering (CACHE-009)"
)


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


@PHASE_3B
def test_the_runner_refuses_a_duplicate_number(tmp_path: Path) -> None:
    for name in ("0001_initial.sql", "0002_a.sql", "0002_b.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        pending_migrations(tmp_path, applied=[1, 2])


@PHASE_3B
def test_the_runner_refuses_a_migration_older_than_one_applied(tmp_path: Path) -> None:
    for name in ("0001_initial.sql", "0002_late.sql", "0003_newer.sql"):
        (tmp_path / name).write_text("SELECT 1;\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        pending_migrations(tmp_path, applied=[1, 3])
