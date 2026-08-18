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


def clip_limit(limit: int | None) -> int:
    """Clamp an operator-supplied limit to ``[1, MAX_LIMIT]``; None → DEFAULT_LIMIT.

    Veloce's MCP dispatch does not propagate ``Body(default, embed=True)``
    into the tool schema — an MCP caller omitting ``limit`` lands here with
    ``limit=None`` even though the signature says ``int = 100``. Treating
    None as DEFAULT_LIMIT keeps the MCP wire tolerant without every handler
    repeating the coercion.
    """
    if limit is None:
        return DEFAULT_LIMIT
    return max(1, min(limit, MAX_LIMIT))


def clip_offset(offset: int | None) -> int:
    """Clamp an operator-supplied offset to ``[0, ∞)``; None → 0.

    Same MCP wire quirk as :func:`clip_limit`: an omitted ``offset`` field
    reaches the handler as None, and downstream slicing (``items[o : o + n]``)
    crashes with ``TypeError`` on ``o + n``. Coercing None → 0 here keeps
    that surface tolerant.
    """
    return max(0, offset or 0)


__all__ = ["DEFAULT_LIMIT", "MAX_LIMIT", "clip_limit", "clip_offset"]
