"""Which numbered ``NNNN_name.sql`` migrations still need to run, shared by every SQL backend."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from notesmcp.core.errors import ConfigError


def migration_version(path: Path) -> int:
    """The leading number of ``0003_add_x.sql``; a name without one is a packaging bug."""
    prefix = path.stem.split("_", 1)[0]
    if not prefix.isdigit():
        raise ConfigError(f"migration file {path.name!r} must start with a version number")
    return int(prefix)


def pending_migrations(directory: Path, applied: Collection[int]) -> list[tuple[int, Path]]:
    """Unapplied migrations in ascending version order."""
    found = sorted(((migration_version(p), p) for p in directory.glob("*.sql")), key=lambda t: t[0])
    return [(version, path) for version, path in found if version not in applied]


__all__ = ["migration_version", "pending_migrations"]
