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
    """Unapplied migrations in ascending version order.

    Refuses two files with one number (one would be skipped forever) and an unapplied file
    numbered below the highest applied version (it would run out of order).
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
    late = [path.name for version, path in pending if version < highest]
    if late:
        raise ConfigError(
            f"migrations {', '.join(late)} in {directory} are not applied but are numbered "
            f"below the highest applied version {highest}; renumber them after it"
        )
    return pending


__all__ = ["migration_version", "pending_migrations"]
