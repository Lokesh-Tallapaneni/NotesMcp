"""The built-in specs carry today's values unchanged (equality tests against their old homes).

``credential_schema_baseline.json`` was captured from each source class's ``CREDENTIAL_SCHEMA``
before the literals moved into ``notesmcp.registry.builtins``; a changed key or env var would
orphan saved encrypted credentials, so it may never change silently.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import lookup
from notesmcp.registry.spec import Capability, Display, ProviderSpec, SyncPolicy
from notesmcp.sources.local.spec import LOCAL_SPEC

ROOT = Path(__file__).resolve().parents[2]
BASELINE = json.loads(
    Path(__file__).with_name("credential_schema_baseline.json").read_text(encoding="utf-8")
)
SPECS = {spec.name: spec for spec in lookup.specs()}
IDS = list(SPECS)

_LIGHT_PROBE = """
import sys
from notesmcp.registry import lookup
lookup.catalog()
for name in lookup.names():
    lookup.get(name).credentials
def provider_code(m):  # a spec module or an (empty) provider folder package is light
    if not m.startswith("notesmcp.sources"):
        return False
    return not (m.endswith(".spec") or hasattr(sys.modules[m], "__path__"))
heavy = sorted(
    m for m in sys.modules
    if m == "httpx" or m.startswith(("httpx.", "notesmcp.adapters")) or provider_code(m)
)
print(heavy)
sys.exit(1 if heavy else 0)
"""


def test_the_names_are_todays_registry_in_order() -> None:
    assert lookup.names() == (
        "local",
        "github",
        "notion",
        "azure",
        "todoist",
        "dropbox",
        "s3",
        "gdrive",
    )
    # Blob sources name themselves per instance; every class-level name is its spec's.
    assert all(getattr(lookup.load_source_class(n), "name", n) == n for n in lookup.names())


def test_the_baseline_covers_every_remote_spec() -> None:
    assert set(BASELINE) == set(IDS)


@pytest.mark.parametrize("name", IDS)
def test_credentials_equal_the_captured_baseline(name: str) -> None:
    schema = SPECS[name].credentials
    old = BASELINE[name]
    assert schema.source == old["source"]
    assert schema.title == old["title"]
    # Validators are behaviour, not part of what is stored under the key and env var.
    fields = [
        {k: v for k, v in dataclasses.asdict(f).items() if k != "validate"} for f in schema.fields
    ]
    assert fields == old["fields"]


@pytest.mark.parametrize("name", IDS)
def test_the_source_class_uses_the_spec_schema(name: str) -> None:
    assert lookup.load_source_class(name).CREDENTIAL_SCHEMA is SPECS[name].credentials


def test_the_blob_module_aliases_are_the_spec_schemas() -> None:
    from notesmcp.sources.blob import source as blob

    assert blob.DROPBOX_CREDENTIAL_SCHEMA is SPECS["dropbox"].credentials
    assert blob.S3_CREDENTIAL_SCHEMA is SPECS["s3"].credentials
    assert blob.GDRIVE_CREDENTIAL_SCHEMA is SPECS["gdrive"].credentials


def test_families() -> None:
    assert {n: lookup.family(n) for n in IDS} == {
        "local": "local",
        "github": "github",
        "notion": "notion",
        "azure": "azure",
        "todoist": "todoist",
        "dropbox": "blob",
        "s3": "blob",
        "gdrive": "blob",
    }


def test_webhook_specs_match_todays_handlers() -> None:
    with_webhook = {s.name: s.webhook for s in lookup.specs() if s.webhook is not None}
    assert set(with_webhook) == {"github"}
    assert with_webhook["github"] is not None
    assert with_webhook["github"].delivery_header == "x-github-delivery"
    # The secret is declared exactly where a webhook is accepted.
    declares_secret = {
        s.name
        for s in lookup.specs()
        if any(f.key == "webhook_secret" for f in s.credentials.fields)
    }
    assert declares_secret == set(with_webhook)


def test_titles_equal_the_old_registry() -> None:
    assert {s.name: s.title for s in lookup.specs()} == {
        "local": "Local notes",
        "github": "GitHub",
        "notion": "Notion",
        "azure": "Azure DevOps",
        "todoist": "Todoist",
        "dropbox": "Dropbox",
        "s3": "Amazon S3",
        "gdrive": "Google Drive",
    }


def test_reading_every_spec_loads_no_provider_code() -> None:
    probe = subprocess.run(
        [sys.executable, "-c", _LIGHT_PROBE], capture_output=True, text=True, check=False
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr


def test_an_unknown_name_fails_loud() -> None:
    with pytest.raises(ConfigError, match="unknown provider 'nope'"):
        lookup.get("nope")


def test_the_catalog_carries_display_and_capabilities() -> None:
    entries = {e.name: e for e in lookup.catalog()}
    assert list(entries) == list(lookup.names())
    github = entries["github"]
    assert (github.title, github.short_code, github.hide_ref) == ("GitHub", "GH", False)
    assert github.capabilities == tuple(sorted(c.value for c in SPECS["github"].capabilities))
    assert entries["notion"].hide_ref is True


def test_capabilities_lookup() -> None:
    assert lookup.capabilities("local") == frozenset()
    assert lookup.capabilities("github") == SPECS["github"].capabilities


# --- registry-level checks -------------------------------------------------------------------


class _Named:
    name = "fake"
    is_remote = True
    CREDENTIAL_SCHEMA = CredentialSchema(source="fake", title="Fake", fields=())


class _Unnamed:
    is_remote = True
    CREDENTIAL_SCHEMA = _Named.CREDENTIAL_SCHEMA


def _fake(**overrides: Any) -> ProviderSpec:
    values: dict[str, Any] = {
        "name": "fake",
        "title": "Fake",
        "display": Display(short_code="FK"),
        "credentials": _Named.CREDENTIAL_SCHEMA,
        "load_source": lambda: _Named,
        "sync": SyncPolicy(stale_secs=600, ratelimit_floor=0),
    }
    values.update(overrides)
    return ProviderSpec(**values)


def test_the_builtins_pass_the_registry_checks() -> None:
    lookup.validate_registry(lookup.specs())


def test_a_duplicate_name_is_refused() -> None:
    with pytest.raises(ConfigError, match="twice"):
        lookup.validate_registry(
            (*lookup.specs(), _fake(), _fake(display=Display(short_code="F2")))
        )


def test_a_duplicate_short_code_is_refused() -> None:
    with pytest.raises(ConfigError, match="short_code 'GH'"):
        lookup.validate_registry((*lookup.specs(), _fake(display=Display(short_code="GH"))))


def test_local_is_only_the_builtin_local_spec() -> None:
    impostor = replace(LOCAL_SPEC, display=Display(short_code="LO"))
    with pytest.raises(ConfigError, match="local"):
        lookup.validate_registry((impostor,))


def test_a_class_with_another_schema_is_refused() -> None:
    class Other(_Named):
        CREDENTIAL_SCHEMA = CredentialSchema(source="fake", title="Fake", fields=())

    with pytest.raises(ConfigError, match="CREDENTIAL_SCHEMA"):
        lookup.check_source_class(_fake(), Other)


def test_a_class_with_another_name_is_refused() -> None:
    class Other(_Named):
        name = "other"

    with pytest.raises(ConfigError, match="'other'"):
        lookup.check_source_class(_fake(), Other)


def test_an_unnamed_class_is_allowed_only_in_a_family() -> None:
    with pytest.raises(ConfigError, match="no class-level name"):
        lookup.check_source_class(_fake(), _Unnamed)
    assert lookup.check_source_class(_fake(family="blob"), _Unnamed) is _Unnamed


def test_a_matching_class_is_returned() -> None:
    assert lookup.check_source_class(_fake(), _Named) is _Named


def test_a_class_without_a_declared_capabilitys_methods_is_refused() -> None:
    spec = _fake(capabilities=frozenset({Capability.SET_DUE, Capability.LABELS}))
    with pytest.raises(ConfigError, match="add_remote_label, remove_remote_label, set_due"):
        lookup.check_source_class(spec, _Named)


def test_a_class_with_every_declared_capabilitys_methods_is_returned() -> None:
    class Due(_Named):
        async def set_due(self) -> None: ...

    spec = _fake(capabilities=frozenset({Capability.SET_DUE}))
    assert lookup.check_source_class(spec, Due) is Due


def test_todoist_does_not_offer_a_status_it_cannot_write() -> None:
    # Its set_remote_status always refuses, so offering it would draw a drop target that fails.
    assert Capability.SET_STATUS not in lookup.capabilities("todoist")
    assert Capability.LABELS in lookup.capabilities("todoist")
