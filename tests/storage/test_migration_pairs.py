"""After the Postgres baseline, every schema change ships as a SQLite file and a Postgres file."""

from __future__ import annotations

from pathlib import Path

from notesmcp.cache.unified import _MIGRATIONS_DIR, _POSTGRES_MIGRATIONS_DIR
from notesmcp.storage.migrations import unpaired_migrations


def test_every_migration_after_the_baseline_exists_on_both_backends() -> None:
    assert unpaired_migrations(_MIGRATIONS_DIR, _POSTGRES_MIGRATIONS_DIR) == []


def test_a_migration_on_one_backend_only_is_named(tmp_path: Path) -> None:
    sqlite, postgres = tmp_path / "sqlite", tmp_path / "postgres"
    sqlite.mkdir()
    postgres.mkdir()
    for name in ("0051_a.sql", "0052_b.sql", "0053_c.sql"):
        (sqlite / name).write_text("SELECT 1;")
    (postgres / "0052_baseline.sql").write_text("SELECT 1;")
    (postgres / "0054_d.sql").write_text("SELECT 1;")

    assert unpaired_migrations(sqlite, postgres) == [
        "0053_c.sql has no Postgres twin",
        "0054_d.sql has no SQLite twin",
    ]
