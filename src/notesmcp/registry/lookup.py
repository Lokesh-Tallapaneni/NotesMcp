"""Read-only lookups over the provider registry; built once at import and never mutated."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from notesmcp.core.errors import ConfigError
from notesmcp.registry.discovery import all_specs
from notesmcp.registry.spec import Capability, ProviderClass, ProviderSpec
from notesmcp.sources.local.spec import LOCAL_SPEC


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    """What a page or client needs to show a provider."""

    name: str
    title: str
    short_code: str
    hide_ref: bool
    capabilities: tuple[str, ...]


def validate_registry(specs: Iterable[ProviderSpec]) -> None:
    """Raise ``ConfigError`` unless names and short codes are unique and ``local`` is built in."""
    names: set[str] = set()
    codes: dict[str, str] = {}
    for spec in specs:
        if spec.name in names:
            raise ConfigError(f"provider {spec.name!r} is registered twice")
        names.add(spec.name)
        code = spec.display.short_code
        if code in codes:
            raise ConfigError(
                f"short_code {code!r} is used by both {codes[code]!r} and {spec.name!r}"
            )
        codes[code] = spec.name
        if spec.name == LOCAL_SPEC.name and spec is not LOCAL_SPEC:
            raise ConfigError("the name 'local' belongs to the built-in local storage")


def _index(specs: tuple[ProviderSpec, ...]) -> Mapping[str, ProviderSpec]:
    validate_registry(specs)
    if LOCAL_SPEC not in specs:
        # Discovery found no local storage: a frozen build without the hooks in _pyinstaller/.
        raise ConfigError("the provider registry has no 'local' storage; provider folders missing")
    return MappingProxyType({spec.name: spec for spec in specs})


_SPECS: Mapping[str, ProviderSpec] = _index(all_specs())


def names() -> tuple[str, ...]:
    """Every registered provider name, in registration order."""
    return tuple(_SPECS)


def specs() -> tuple[ProviderSpec, ...]:
    """Every registered spec, in registration order."""
    return tuple(_SPECS.values())


def get(name: str) -> ProviderSpec:
    """The spec registered as ``name``; ``ConfigError`` naming the known ones otherwise."""
    spec = _SPECS.get(name)
    if spec is None:
        raise ConfigError(f"unknown provider {name!r}; known: {', '.join(_SPECS)}")
    return spec


def is_registered(name: str) -> bool:
    return name in _SPECS


def capabilities(name: str) -> frozenset[Capability]:
    return get(name).capabilities


def has_capability(name: str, capability: Capability) -> bool:
    """True when ``name`` is registered and its spec declares ``capability``."""
    spec = _SPECS.get(name)
    return spec is not None and capability in spec.capabilities


def family(name: str) -> str:
    """The shared cache and stale-setting group: the family when set, else the name itself."""
    spec = get(name)
    return spec.family or spec.name


def catalog() -> tuple[CatalogEntry, ...]:
    return tuple(
        CatalogEntry(
            name=spec.name,
            title=spec.title,
            short_code=spec.display.short_code,
            hide_ref=spec.display.hide_ref,
            capabilities=tuple(sorted(c.value for c in spec.capabilities)),
        )
        for spec in _SPECS.values()
    )


def check_source_class(spec: ProviderSpec, cls: type[ProviderClass]) -> type[ProviderClass]:
    """Return ``cls`` if it declares ``spec``'s schema and name; ``ConfigError`` otherwise."""
    if cls.CREDENTIAL_SCHEMA is not spec.credentials:
        raise ConfigError(
            f"provider {spec.name!r}: {cls.__name__}.CREDENTIAL_SCHEMA is not the spec's schema"
        )
    declared = getattr(cls, "name", None)
    if declared is None:
        # A family class (blob) is named per instance by its backend.
        if spec.family is None:
            raise ConfigError(f"provider {spec.name!r}: {cls.__name__} has no class-level name")
    elif declared != spec.name:
        raise ConfigError(f"provider {spec.name!r}: {cls.__name__} is named {declared!r}")
    return cls


def load_source_class(name: str) -> type[ProviderClass]:
    """Import the provider class registered as ``name`` and check it against its spec."""
    spec = get(name)
    return check_source_class(spec, spec.load_source())


__all__ = [
    "CatalogEntry",
    "capabilities",
    "catalog",
    "check_source_class",
    "family",
    "get",
    "has_capability",
    "is_registered",
    "load_source_class",
    "names",
    "specs",
    "validate_registry",
]
