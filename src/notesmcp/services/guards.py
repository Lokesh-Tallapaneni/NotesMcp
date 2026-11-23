"""Narrow a service to the aggregator or fail with a typed error the web layer maps to a status."""

from __future__ import annotations

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import NotConfiguredError
from notesmcp.services.types import WriteService


class NotAggregatorError(Exception):
    """Raised when an endpoint requires AggregatorService but got ItemService."""


class UnknownSourceError(Exception):
    """Raised when a route references a source name that is not registered."""


def require_aggregator(svc: WriteService, *, what: str = "endpoint") -> AggregatorService:
    """Return ``svc`` narrowed to ``AggregatorService`` or raise ``NotAggregatorError``.

    ``what`` shapes the error message ("events require aggregator", "webhooks require
    aggregator", etc.) so the surfaced message stays close to the call site's intent.
    """
    if not isinstance(svc, AggregatorService):
        raise NotAggregatorError(f"{what} requires multi-source aggregator")
    return svc


def require_source(svc: WriteService, name: str | None, *, enabled: bool = False) -> None:
    """Refuse a source filter that names no enabled source.

    A name no source type has is ``unknown_source``. A real source type that is not enabled
    still filters cached items, so it passes unless ``enabled`` asks for the provider itself,
    which is then ``source_not_configured``. ``None`` (no filter) passes.
    """
    if name is None:
        return
    from notesmcp.sources._registry import all_sources, get_source

    if isinstance(svc, AggregatorService) and svc.has_source(name):
        return
    if get_source(name) is None:
        known = ", ".join(sorted(e.name for e in all_sources()))
        raise UnknownSourceError(f"no source named {name!r}; sources are {known}")
    if enabled and isinstance(svc, AggregatorService):
        raise NotConfiguredError(name)


__all__ = [
    "NotAggregatorError",
    "UnknownSourceError",
    "require_aggregator",
    "require_source",
]
