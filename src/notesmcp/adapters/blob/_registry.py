"""Registry of _BlobStore factories keyed by backend name.

Each store module self-registers by applying `@register_store("<name>")` to its
class at module import time. `BlobAdapter.for_store` looks up the registry to
build a store + adapter pair without per-store branching at the call site.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from notesmcp.adapters.blob._store import _BlobStore

_StoreT = TypeVar("_StoreT", bound=_BlobStore)

_STORE_REGISTRY: dict[str, Callable[..., _BlobStore]] = {}


def register_store(name: str) -> Callable[[type[_StoreT]], type[_StoreT]]:
    """Decorator: register a _BlobStore class as the factory for `name`."""

    def _wrap(cls: type[_StoreT]) -> type[_StoreT]:
        _STORE_REGISTRY[name] = cls
        return cls

    return _wrap


__all__ = ["_STORE_REGISTRY", "register_store"]
