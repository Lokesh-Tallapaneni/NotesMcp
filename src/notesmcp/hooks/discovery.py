"""Find the sync hooks by scanning: every module in ``hooks/`` declares ``HookSpec`` values."""

from __future__ import annotations

import importlib
import pkgutil

from notesmcp.core.errors import ConfigError
from notesmcp.hooks.contract import HookSpec

HOOK_PACKAGE = "notesmcp.hooks"
# Modules of the package that are its machinery, not hooks.
_NOT_HOOKS = frozenset({"contract", "discovery"})


def discover_hooks(package: str = HOOK_PACKAGE) -> tuple[HookSpec, ...]:
    """Every hook under ``package``, sorted by ``order`` then name; a name is used once."""
    root = importlib.import_module(package)
    found: dict[str, HookSpec] = {}
    for info in pkgutil.iter_modules(root.__path__):
        if info.ispkg or info.name.startswith("_") or info.name in _NOT_HOOKS:
            continue
        module = importlib.import_module(f"{package}.{info.name}")
        declared = {id(v): v for v in vars(module).values() if isinstance(v, HookSpec)}
        if not declared:
            raise ConfigError(f"{module.__name__} declares no HookSpec")
        for spec in declared.values():
            if spec.name in found and found[spec.name] is not spec:
                raise ConfigError(f"two sync hooks are named {spec.name!r}")
            found[spec.name] = spec
    return tuple(sorted(found.values(), key=lambda spec: (spec.order, spec.name)))


__all__ = ["HOOK_PACKAGE", "discover_hooks"]
