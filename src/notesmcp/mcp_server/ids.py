"""Short-ID prefix resolver. NOT wired into MCP tools in v1 — see README."""

from __future__ import annotations

from collections.abc import Iterable

from notesmcp.core.errors import ConflictError, NotFoundError

MIN_PREFIX = 6
FULL_LEN = 26


def resolve_item_id(value: str, *, candidates: Iterable[str]) -> str:
    """Resolve a full ULID or short prefix to a full ULID from candidates."""
    if len(value) == FULL_LEN:
        return value
    if len(value) < MIN_PREFIX:
        raise NotFoundError(f"id prefix {value!r} too short (min {MIN_PREFIX})")
    matches = [c for c in candidates if c.startswith(value)]
    if not matches:
        raise NotFoundError(f"no id matching prefix {value!r}")
    if len(matches) > 1:
        raise ConflictError(f"prefix {value!r} matches multiple ids: {matches}")
    return matches[0]
