"""The runtimes NotesMCP can keep running, found by scanning ``runtimes/<name>/spec.py``.

Only spec modules are imported, so finding the runtimes loads no runtime code; a runtime folder's
``__init__.py`` stays empty for that to hold. A new runtime is a new folder and nothing else.
"""

from __future__ import annotations

import importlib
import pkgutil
from functools import cache

from notesmcp.agent_sessions.runtime import RuntimeFactory, RuntimeSpec
from notesmcp.core.errors import ConfigError

RUNTIME_PACKAGE = "notesmcp.agent_sessions.runtimes"


def discover(package: str = RUNTIME_PACKAGE) -> tuple[RuntimeSpec, ...]:
    """Every runtime spec under ``package``, sorted by ``order`` then name."""
    root = importlib.import_module(package)
    found: list[RuntimeSpec] = []
    for info in pkgutil.iter_modules(root.__path__):
        if not info.ispkg or info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{package}.{info.name}.spec")
        spec = getattr(module, "SPEC", None)
        if not isinstance(spec, RuntimeSpec):
            raise ConfigError(f"{module.__name__} must declare SPEC as a RuntimeSpec")
        if spec.name != info.name:
            raise ConfigError(f"{module.__name__} names its runtime {spec.name!r}, not its folder")
        found.append(spec)
    return tuple(sorted(found, key=lambda spec: (spec.order, spec.name)))


@cache
def specs() -> tuple[RuntimeSpec, ...]:
    return discover()


def names() -> tuple[str, ...]:
    return tuple(spec.name for spec in specs())


def get(name: str) -> RuntimeSpec | None:
    return next((spec for spec in specs() if spec.name == name), None)


def label(name: str) -> str:
    """The runtime's display name; an unknown name (a removed runtime) shows as itself."""
    spec = get(name)
    return spec.label if spec is not None else name


def factories() -> dict[str, RuntimeFactory]:
    """Each runtime's constructor by name; imports every runtime module."""
    return {spec.name: spec.load() for spec in specs()}


__all__ = ["RUNTIME_PACKAGE", "discover", "factories", "get", "label", "names", "specs"]
