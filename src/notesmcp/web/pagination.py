"""Shared pagination limits for list-style read endpoints.

Every dashboard and enumeration op honours ``MAX_LIMIT`` so a hostile or
accidental huge result set can't grow the JSON payload past a few MB.
Operator-supplied ``limit`` values above ``MAX_LIMIT`` are clipped and
reported via each endpoint's ``truncated`` flag.

Context-specific page sizes that don't share the operator-facing default
(``_LINKS_PAGE_SIZE`` per direction, ``_LIST_TAGS_PAGE_SIZE``,
``_CONSOLE_PAGE_SIZE``, ``_CONSOLE_TRUNCATION_HINT``) stay in their own
route modules — they mean different things and shouldn't move together.
"""

from __future__ import annotations

from typing import Final

DEFAULT_LIMIT: Final = 100
MAX_LIMIT: Final = 500


def clip_limit(limit: int) -> int:
    """Clamp an operator-supplied limit to ``[1, MAX_LIMIT]``."""
    return max(1, min(limit, MAX_LIMIT))


def clip_offset(offset: int) -> int:
    """Clamp an operator-supplied offset to ``[0, ∞)``."""
    return max(0, offset)


__all__ = ["DEFAULT_LIMIT", "MAX_LIMIT", "clip_limit", "clip_offset"]
