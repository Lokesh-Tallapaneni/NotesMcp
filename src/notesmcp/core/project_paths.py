"""A project's place among its ancestors, over raw project rows."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

PATH_SEPARATOR: Final[str] = " › "  # noqa: RUF001


def project_chain(pid: str, projects: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The project's id and its ancestors' ids, innermost first, as far as ``projects`` holds
    them; stops at a cycle."""
    chain: list[str] = []
    at: str | None = pid
    while at and at in projects and at not in chain:
        chain.append(at)
        parent = projects[at]["parent_id"]
        at = str(parent) if parent else None
    return chain


def project_path(
    pid: str, projects: Mapping[str, Mapping[str, Any]], separator: str = PATH_SEPARATOR
) -> str:
    """The project's name after its ancestors' names, as pickers show it; stops at a cycle."""
    chain = project_chain(pid, projects)
    return separator.join(str(projects[at]["name"]) for at in reversed(chain))


__all__ = ["PATH_SEPARATOR", "project_chain", "project_path"]
