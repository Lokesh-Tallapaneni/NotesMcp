"""Which numbered ``NNNN_name.sql`` migrations still need to run, shared by every SQL backend."""

from __future__ import annotations

import re
from collections.abc import Collection
from pathlib import Path

from notesmcp.core.errors import ConfigError

# A line ``-- rebuild`` in a file that drops and recreates a table (SQLite cannot alter a CHECK
# or a column type): it runs with foreign keys off, so the drop does not cascade into children.
REBUILD_MARK = re.compile(r"^-- rebuild\b", re.MULTILINE)


def migration_version(path: Path) -> int:
    """The leading number of ``0003_add_x.sql``; a name without one is a packaging bug."""
    prefix = path.stem.split("_", 1)[0]
    if not prefix.isdigit():
        raise ConfigError(f"migration file {path.name!r} must start with a version number")
    return int(prefix)


def newest_known(directory: Path) -> int:
    """The highest migration this binary ships for the backend (0: none)."""
    return max((migration_version(p) for p in directory.glob("*.sql")), default=0)


def newer_schema_error(highest: int, known: int) -> ConfigError:
    """Startup's refusal of a database a newer NotesMCP upgraded."""
    return ConfigError(
        f"this database is at schema version {highest}, newer than this NotesMCP knows "
        f"({known}): a newer NotesMCP upgraded it. Run that version or a later one."
    )


def pending_migrations(directory: Path, applied: Collection[int]) -> list[tuple[int, Path]]:
    """Unapplied migrations in ascending version order.

    Refuses two files with one number (one would be skipped forever), an unapplied file
    numbered below the highest applied version (it would run out of order), and a database a
    newer NotesMCP upgraded (its schema, functions and indexes may not suit this one).
    """
    found = sorted((migration_version(p), p) for p in directory.glob("*.sql"))
    by_version: dict[int, list[str]] = {}
    for version, path in found:
        by_version.setdefault(version, []).append(path.name)
    duplicates = {v: names for v, names in by_version.items() if len(names) > 1}
    if duplicates:
        listed = "; ".join(f"{v}: {', '.join(names)}" for v, names in sorted(duplicates.items()))
        raise ConfigError(f"migrations in {directory} share a version number ({listed})")
    pending = [(version, path) for version, path in found if version not in applied]
    highest = max(applied, default=0)
    known = max((version for version, _ in found), default=0)
    if found and highest > known:
        raise newer_schema_error(highest, known)
    late = [path.name for version, path in pending if version < highest]
    if late:
        raise ConfigError(
            f"migrations {', '.join(late)} in {directory} are not applied but are numbered "
            f"below the highest applied version {highest}; renumber them after it"
        )
    return pending


def baseline_migration(directory: Path) -> tuple[int, Path] | None:
    """The ``NNNN_baseline.sql`` a new database starts from: the whole schema at version NNNN."""
    found = sorted(p for p in directory.glob("*_baseline.sql"))
    if len(found) > 1:
        raise ConfigError(f"{directory} holds more than one baseline: {[p.name for p in found]}")
    return (migration_version(found[0]), found[0]) if found else None


def unpaired_migrations(sqlite_dir: Path, postgres_dir: Path) -> list[str]:
    """Migrations after the Postgres baseline that exist for one backend only."""
    baseline = baseline_migration(postgres_dir)
    since = baseline[0] if baseline else 0
    lite = {migration_version(p): p.name for p in sqlite_dir.glob("*.sql")}
    pg = {migration_version(p): p.name for p in postgres_dir.glob("*.sql")}
    missing = [f"{lite[v]} has no Postgres twin" for v in lite if v > since and v not in pg]
    missing += [f"{pg[v]} has no SQLite twin" for v in pg if v > since and v not in lite]
    return sorted(missing)


__all__ = [
    "REBUILD_MARK",
    "baseline_migration",
    "migration_version",
    "pending_migrations",
    "unpaired_migrations",
]
