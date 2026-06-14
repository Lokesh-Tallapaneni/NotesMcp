"""Aggregator-layer exception hierarchy."""

from __future__ import annotations

from notesmcp.core.errors import NotesMCPError


class ReadOnlyError(NotesMCPError):
    """Raised when a write is attempted on an item that came from a remote source.

    v1 is read-only on every source except `local`. The MCP exception handler
    maps this to `{code: 'read_only', message: ...}` in tool responses, and
    the web error handler maps it to 400.
    """

    code = "read_only"

    def __init__(self, *, source: str, item_id: str) -> None:
        self.source = source
        self.item_id = item_id
        super().__init__(
            f"item {item_id} belongs to source={source!r}; remote items are read-only in v1"
        )


__all__ = ["ReadOnlyError"]
