"""Entry checks on today's static registry (sources/_registry.py).

``SourceProvider`` is not ``runtime_checkable``, so a class is checked against the verbs the
Protocol declares instead of with ``isinstance``.
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from notesmcp.aggregator.provider import SourceProvider
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.sources._registry import _ENTRIES, SourceProviderEntry, all_sources

# Blob classes have no class-level name; from_credentials returns a BlobSource named per backend.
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
    names = [name for name, _cls, _title in _ENTRIES]
    assert len(names) == len(set(names))


def test_source_name_enum_matches_the_registry() -> None:
    assert {member.value for member in SourceName} == set(IDS)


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
    source: Any = await entry.cls.from_credentials(cache=None, creds=_fake_creds(entry))
    assert source.name == entry.name


@pytest.mark.parametrize("entry", ENTRIES, ids=IDS)
def test_credential_schema_source_equals_the_entry_name(entry: SourceProviderEntry) -> None:
    schema = entry.cls.CREDENTIAL_SCHEMA
    assert isinstance(schema, CredentialSchema)
    assert schema.source == entry.name


def test_local_has_an_empty_credential_schema() -> None:
    local = next(e for e in ENTRIES if e.name == SourceName.LOCAL.value)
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
