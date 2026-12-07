"""Find hooks and scheduled jobs by scanning: each module in ``hooks/`` declares at least one."""

from __future__ import annotations

import importlib
import pkgutil

from notesmcp.core.errors import ConfigError
from notesmcp.hooks.contract import HookSpec, JobSpec

HOOK_PACKAGE = "notesmcp.hooks"
# Modules of the package that are its machinery, not hooks.
_NOT_HOOKS = frozenset({"contract", "discovery"})


def _declared(package: str) -> dict[str, HookSpec | JobSpec]:
    """Every ``HookSpec`` and ``JobSpec`` under ``package`` by name; a name is used once."""
    root = importlib.import_module(package)
    found: dict[str, HookSpec | JobSpec] = {}
    for info in pkgutil.iter_modules(root.__path__):
        if info.ispkg or info.name.startswith("_") or info.name in _NOT_HOOKS:
            continue
        module = importlib.import_module(f"{package}.{info.name}")
        declared = {id(v): v for v in vars(module).values() if isinstance(v, HookSpec | JobSpec)}
        if not declared:
            raise ConfigError(f"{module.__name__} declares no HookSpec or JobSpec")
        for spec in declared.values():
            if spec.name in found and found[spec.name] is not spec:
                raise ConfigError(f"two hooks or jobs are named {spec.name!r}")
            found[spec.name] = spec
    return found


def discover_hooks(package: str = HOOK_PACKAGE) -> tuple[HookSpec, ...]:
    """Every hook under ``package``, sorted by ``order`` then name."""
    hooks = [s for s in _declared(package).values() if isinstance(s, HookSpec)]
    return tuple(sorted(hooks, key=lambda spec: (spec.order, spec.name)))


def discover_jobs(package: str = HOOK_PACKAGE) -> tuple[JobSpec, ...]:
    """Every scheduled job under ``package``, sorted by name."""
    jobs = [s for s in _declared(package).values() if isinstance(s, JobSpec)]
    return tuple(sorted(jobs, key=lambda spec: spec.name))


__all__ = ["HOOK_PACKAGE", "discover_hooks", "discover_jobs"]
