"""Find provider specs by scanning: every ``sources/<name>/spec.py`` declares ``SPEC`` or ``SPECS``.

Only the spec module is imported, so discovery loads no provider code or HTTP client; a provider
folder's ``__init__.py`` must stay empty for that to hold.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

from notesmcp.core.errors import ConfigError
from notesmcp.registry.spec import ProviderSpec

PROVIDER_PACKAGE = "notesmcp.sources"


def specs_of(module: ModuleType) -> tuple[ProviderSpec, ...]:
    """The specs a provider's ``spec`` module declares: ``SPECS`` (a family) or ``SPEC``."""
    declared = getattr(module, "SPECS", None)
    if declared is None and hasattr(module, "SPEC"):
        declared = (module.SPEC,)
    if not declared or not all(isinstance(spec, ProviderSpec) for spec in declared):
        raise ConfigError(f"{module.__name__} must declare SPEC or SPECS as ProviderSpec values")
    return tuple(declared)


def discover(package: str = PROVIDER_PACKAGE) -> tuple[ProviderSpec, ...]:
    """Every spec under ``package``, sorted by ``order`` then name."""
    root = importlib.import_module(package)
    found: list[ProviderSpec] = []
    for info in pkgutil.iter_modules(root.__path__):
        if not info.ispkg or info.name.startswith("_"):
            continue
        name = f"{package}.{info.name}.spec"
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as missing:
            if missing.name != name:
                raise
            continue
        found.extend(specs_of(module))
    return tuple(sorted(found, key=lambda spec: (spec.order, spec.name)))


__all__ = ["PROVIDER_PACKAGE", "discover", "specs_of"]
