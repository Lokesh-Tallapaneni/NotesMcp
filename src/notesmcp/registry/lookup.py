"""Read-only lookups over the provider registry.

The entry point builds it with ``load()`` before anything else, so a plugin that fails to load
is a config error ``main()`` reports in one line. Code that runs without the entry point (tests,
tools) gets the registry on its first lookup.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from types import MappingProxyType

from notesmcp.core.errors import ConfigError
from notesmcp.registry.discovery import all_specs
from notesmcp.registry.spec import CAPABILITY_VERBS, Capability, ProviderClass, ProviderSpec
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


_SPECS: Mapping[str, ProviderSpec] | None = None


def load(*, plugins: bool | None = None) -> None:
    """Build the registry from the provider folders, plus installed plugins when switched on.

    ``plugins`` defaults to ``NOTESMCP_PLUGINS``; a plugin that fails to load is a ``ConfigError``.
    """
    global _SPECS
    _SPECS = _index(all_specs(plugins=plugins))


def _registry() -> Mapping[str, ProviderSpec]:
    if _SPECS is None:
        load()
    assert _SPECS is not None
    return _SPECS


@contextmanager
def extended(*extra: ProviderSpec) -> Iterator[None]:
    """The registry with ``extra`` added for the block, checked like any other provider."""
    global _SPECS
    saved = _registry()
    _SPECS = _index((*saved.values(), *extra))
    try:
        yield
    finally:
        _SPECS = saved


def names() -> tuple[str, ...]:
    """Every registered provider name, in registration order."""
    return tuple(_registry())


def specs() -> tuple[ProviderSpec, ...]:
    """Every registered spec, in registration order."""
    return tuple(_registry().values())


def get(name: str) -> ProviderSpec:
    """The spec registered as ``name``; ``ConfigError`` naming the known ones otherwise."""
    registry = _registry()
    spec = registry.get(name)
    if spec is None:
        raise ConfigError(f"unknown provider {name!r}; known: {', '.join(registry)}")
    return spec


def is_registered(name: str) -> bool:
    return name in _registry()


def title_of(name: str) -> str:
    """A source's display name ("Todoist"), or ``name`` itself when no provider has it."""
    return get(name).title if is_registered(name) else name


def capabilities(name: str) -> frozenset[Capability]:
    return get(name).capabilities


def has_capability(name: str, capability: Capability) -> bool:
    """True when ``name`` is registered and its spec declares ``capability``."""
    spec = _registry().get(name)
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
        for spec in _registry().values()
    )


def check_source_class(spec: ProviderSpec, cls: type[ProviderClass]) -> type[ProviderClass]:
    """Return ``cls`` if it declares ``spec``'s schema and name and has a method for every verb
    of every capability the spec declares; ``ConfigError`` otherwise."""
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
    # Without this, a declared capability with no method fails as a 500 on its first write.
    missing = sorted(
        verb
        for capability in spec.capabilities
        for verb in CAPABILITY_VERBS.get(capability, ())
        if not callable(getattr(cls, verb, None))
    )
    if missing:
        raise ConfigError(
            f"provider {spec.name!r}: {cls.__name__} declares capabilities without the "
            f"methods {', '.join(missing)}"
        )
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
    "extended",
    "family",
    "get",
    "has_capability",
    "is_registered",
    "load",
    "load_source_class",
    "names",
    "specs",
    "title_of",
    "validate_registry",
]
