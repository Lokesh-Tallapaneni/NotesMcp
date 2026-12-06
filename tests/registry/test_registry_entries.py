"""Entry checks on sources/_registry.py, the view over ``notesmcp.registry``.

``SourceProvider`` is not ``runtime_checkable``, so a class is checked against the verbs the
Protocol declares instead of with ``isinstance``.
"""

from __future__ import annotations

import inspect
import subprocess
import sys
from typing import Any

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.models import LOCAL_SOURCE
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.contract import SourceProvider
from notesmcp.registry import lookup
from notesmcp.sources._registry import SourceProviderEntry, all_sources, get_source
from tests.providers._context import source_context

# Blob classes have no class-level name; each instance takes its name from its context.
BLOB_FAMILY = frozenset({"dropbox", "s3", "gdrive"})
ENTRIES = all_sources()
IDS = [entry.name for entry in ENTRIES]


def _protocol_members() -> tuple[set[str], set[str]]:
    attributes = set(SourceProvider.__annotations__)
    methods = {
        name
        for name, value in vars(SourceProvider).items()
        if not name.startswith("_")
        and (callable(value) or isinstance(value, classmethod | property))
    }
    return attributes, methods


def _fake_creds(entry: SourceProviderEntry) -> dict[str, str | None]:
    schema: CredentialSchema = entry.cls.CREDENTIAL_SCHEMA
    values = {"region": "eu-west-1", "bucket": "notes-bucket"}
    return {f.key: values.get(f.key, "abcDEF123") for f in schema.fields}


def test_registry_names_are_unique() -> None:
    names = [entry.name for entry in all_sources()]
    assert len(names) == len(set(names))


def test_the_view_follows_the_registry() -> None:
    assert tuple(IDS) == lookup.names()
    for entry in ENTRIES:
        assert entry.cls is lookup.load_source_class(entry.name)
        assert entry.title == lookup.get(entry.name).title


def test_get_source_returns_the_entry_or_none() -> None:
    entry = get_source("github")
    assert entry is not None
    assert entry.cls is lookup.load_source_class("github")
    assert get_source("nope") is None


def test_importing_the_view_loads_no_provider_module() -> None:
    probe = (
        "import sys\n"
        "import notesmcp.sources._registry\n"
        # Discovery reads each folder's spec; the folder packages themselves are empty.
        "loaded = [m for m in sys.modules if m.startswith('notesmcp.sources.') "
        "and m != 'notesmcp.sources._registry' and not m.endswith('.spec') "
        "and not hasattr(sys.modules[m], '__path__')]\n"
        "print(loaded)\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_each_source_class_is_named_after_its_spec() -> None:
    # Blob sources name themselves per instance, so only a class-level name is compared.
    assert {e.name: getattr(e.cls, "name", e.name) for e in ENTRIES} == {name: name for name in IDS}


def test_the_blob_family_is_registered() -> None:
    assert set(IDS) >= BLOB_FAMILY


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_entry_title_is_not_empty(entry: SourceProviderEntry) -> None:
    assert entry.title.strip()


@pytest.mark.parametrize(
    "entry", [e for e in ENTRIES if e.name not in BLOB_FAMILY], ids=lambda e: e.name
)
def test_class_name_equals_the_entry_name(entry: SourceProviderEntry) -> None:
    assert entry.cls.name == entry.name


@pytest.mark.parametrize(
    "entry", [e for e in ENTRIES if e.name in BLOB_FAMILY], ids=lambda e: e.name
)
def test_blob_class_has_no_class_name(entry: SourceProviderEntry) -> None:
    assert "name" not in {n for klass in entry.cls.__mro__ for n in vars(klass)}


@pytest.mark.parametrize(
    "entry", [e for e in ENTRIES if e.name in BLOB_FAMILY], ids=lambda e: e.name
)
async def test_blob_instance_is_named_after_its_entry(entry: SourceProviderEntry) -> None:
    cache = UnifiedCache(path=":memory:")
    await cache.open()
    try:
        source: Any = await entry.cls.from_context(
            source_context(cache, entry.name, creds=_fake_creds(entry))
        )
        assert source.name == entry.name
    finally:
        await cache.close()


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_credential_schema_source_equals_the_entry_name(entry: SourceProviderEntry) -> None:
    schema = entry.cls.CREDENTIAL_SCHEMA
    assert isinstance(schema, CredentialSchema)
    assert schema.source == entry.name


def test_local_has_an_empty_credential_schema() -> None:
    local = next(e for e in ENTRIES if e.name == LOCAL_SOURCE)
    assert local.cls.CREDENTIAL_SCHEMA.fields == ()


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_class_has_every_source_provider_member(entry: SourceProviderEntry) -> None:
    attributes, methods = _protocol_members()
    instance_only = {"name"} if entry.name in BLOB_FAMILY else set()
    missing = {a for a in attributes - instance_only if not hasattr(entry.cls, a)}
    missing |= {m for m in methods if not hasattr(entry.cls, m)}
    assert not missing


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_async_protocol_verbs_are_async(entry: SourceProviderEntry) -> None:
    _attributes, methods = _protocol_members()
    for verb in methods:
        declared = inspect.getattr_static(SourceProvider, verb)
        if isinstance(declared, property):
            continue
        expected = inspect.iscoroutinefunction(getattr(SourceProvider, verb))
        assert inspect.iscoroutinefunction(getattr(entry.cls, verb)) == expected, verb
