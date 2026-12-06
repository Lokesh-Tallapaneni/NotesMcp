"""Source-name guards that fail with a typed error the web layer maps to a status."""

from __future__ import annotations

from typing import ClassVar

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotConfiguredError, NotesMCPError


class UnknownSourceError(NotesMCPError):
    """Raised when a route references a source name that is not registered."""

    code: ClassVar[str] = "unknown_source"
    status: ClassVar[int] = 404


def require_source(svc: AggregatorService, name: str | None, *, enabled: bool = False) -> None:
    """Refuse a source filter that names no enabled source.

    A name no source type has is ``unknown_source``. A real source type that is not enabled
    still filters cached items, so it passes unless ``enabled`` asks for the provider itself,
    which is then ``source_not_configured``. ``None`` (no filter) passes.
    """
    if name is None:
        return
    from notesmcp.sources._registry import all_sources, get_source

    if svc.has_source(name):
        return
    if get_source(name) is None:
        known = ", ".join(sorted(e.name for e in all_sources()))
        raise UnknownSourceError(f"no source named {name!r}; sources are {known}")
    if enabled:
        raise NotConfiguredError(name)


__all__ = [
    "UnknownSourceError",
    "require_source",
]
