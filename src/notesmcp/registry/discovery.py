"""Find provider specs by scanning: every ``sources/<name>/spec.py`` declares ``SPEC`` or ``SPECS``.

Only the spec module is imported, so discovery loads no provider code or HTTP client; a provider
folder's ``__init__.py`` must stay empty for that to hold. Installed packages can add providers
through the ``notesmcp.providers`` entry-point group, read only when ``NOTESMCP_PLUGINS`` is on.
A plugin is trusted code: it runs in this process with access to the database and every
source's credentials (deploy/operations-safety.md).
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import pkgutil
from types import ModuleType

from notesmcp.core.errors import ConfigError
from notesmcp.registry.spec import ProviderSpec

PROVIDER_PACKAGE = "notesmcp.sources"
PLUGIN_GROUP = "notesmcp.providers"
# Read from the environment, not Settings: plugins add credential settings, so the registry
# is built before Settings.
PLUGINS_ENV = "NOTESMCP_PLUGINS"
_TRUE = frozenset({"1", "true", "yes", "on"})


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


def plugins_enabled() -> bool:
    """Whether third-party provider packages are loaded (off unless ``NOTESMCP_PLUGINS`` is on)."""
    return os.environ.get(PLUGINS_ENV, "").strip().lower() in _TRUE


def plugin_specs(group: str = PLUGIN_GROUP) -> tuple[ProviderSpec, ...]:
    """Specs from installed packages: each entry point names a module declaring SPEC or SPECS.

    A plugin runs inside this server with the same scoped context as a built-in provider; one
    that fails to load stops startup with its name rather than vanishing from the registry.
    """
    found: list[ProviderSpec] = []
    for entry in sorted(importlib.metadata.entry_points(group=group), key=lambda e: e.name):
        try:
            module = entry.load()
        except Exception as exc:
            raise ConfigError(
                f"provider plugin {entry.name!r} ({entry.value}) could not be loaded: {exc}"
            ) from exc
        if not isinstance(module, ModuleType):
            raise ConfigError(
                f"provider plugin {entry.name!r} must name a module declaring SPEC or SPECS"
            )
        found.extend(specs_of(module))
    return tuple(found)


def all_specs(*, plugins: bool | None = None) -> tuple[ProviderSpec, ...]:
    """The built-in providers, plus installed plugins when ``plugins`` (default: the env) is on."""
    load_plugins = plugins_enabled() if plugins is None else plugins
    found = discover() + (plugin_specs() if load_plugins else ())
    return tuple(sorted(found, key=lambda spec: (spec.order, spec.name)))


__all__ = [
    "PLUGINS_ENV",
    "PLUGIN_GROUP",
    "PROVIDER_PACKAGE",
    "all_specs",
    "discover",
    "plugin_specs",
    "plugins_enabled",
    "specs_of",
]
