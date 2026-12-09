"""The projects a fenced agent key may reach: each root project with its sub-projects."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Fence:
    """Project ids a fenced caller may read, and the subset it may also change.

    ``roots`` are the projects the key was given, as ``(project_id, "read" | "write")``; ``read``
    and ``write`` add every sub-project, worked out again on each call so new ones are covered.
    """

    roots: tuple[tuple[str, str], ...]
    read: frozenset[str]
    write: frozenset[str]

    def can_read(self, project_id: str | None) -> bool:
        return project_id is not None and project_id in self.read

    def can_write(self, project_id: str | None) -> bool:
        return project_id is not None and project_id in self.write

    @property
    def single_write_root(self) -> str | None:
        """The one project a new item lands in when the caller names none."""
        writable = [pid for pid, access in self.roots if access == "write"]
        return writable[0] if len(writable) == 1 else None


__all__ = ["Fence"]
