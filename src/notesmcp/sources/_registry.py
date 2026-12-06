"""Source registry view: the provider classes behind ``notesmcp.registry``'s specs.

Providers are declared once, in ``notesmcp.registry.builtins``; this module keeps the
``all_sources()`` / ``get_source()`` shape its callers use and loads each class on demand.

Consumers:
- ``notesmcp.aggregator.registry.build_sources`` — builds the ``sources`` dict.
- ``notesmcp.config`` — validates the credential fields of ``storage_backend``.
- ``notesmcp.credentials.trial`` — trial-builds a transient source from submitted credentials.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from notesmcp.registry import lookup

if TYPE_CHECKING:
    from notesmcp.aggregator.provider import SourceProvider


@dataclass(frozen=True, slots=True)
class SourceProviderEntry:
    """One registered source: its name, class and title."""

    name: str
    cls: type[SourceProvider]
    title: str


def _entry(name: str) -> SourceProviderEntry:
    # load_source_class checks the schema and name; the Protocol fit is pinned by
    # tests/registry/test_registry_entries.py.
    cls = cast("type[SourceProvider]", lookup.load_source_class(name))
    return SourceProviderEntry(name=name, cls=cls, title=lookup.get(name).title)


def all_sources() -> tuple[SourceProviderEntry, ...]:
    """Every registered source in registration order."""
    return tuple(_entry(name) for name in lookup.names())


def get_source(name: str) -> SourceProviderEntry | None:
    """Look up a source entry by name; None if unknown."""
    return _entry(name) if lookup.is_registered(name) else None


__all__ = ["SourceProviderEntry", "all_sources", "get_source"]
