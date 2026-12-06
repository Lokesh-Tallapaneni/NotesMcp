"""The built-in specs carry today's values unchanged (equality tests against their old homes).

``credential_schema_baseline.json`` was captured from each source class's ``CREDENTIAL_SCHEMA``
before the literals moved into ``notesmcp.registry.builtins``; a changed key or env var would
orphan saved encrypted credentials, so it may never change silently.
"""

from __future__ import annotations

import dataclasses
import json
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.models import SourceName
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import lookup
from notesmcp.registry.builtins import BUILTINS, LOCAL_SPEC
from notesmcp.registry.spec import Display, ProviderSpec, SyncPolicy
from notesmcp.services import webhooks

ROOT = Path(__file__).resolve().parents[2]
BASELINE = json.loads(
    Path(__file__).with_name("credential_schema_baseline.json").read_text(encoding="utf-8")
)
DS_JS = (ROOT / "src" / "notesmcp" / "web" / "static" / "ds.js").read_text(encoding="utf-8")
SPECS = {spec.name: spec for spec in BUILTINS}
IDS = list(SPECS)

_LIGHT_PROBE = """
import sys
from notesmcp.registry import lookup
lookup.catalog()
for name in lookup.names():
    lookup.get(name).credentials
heavy = sorted(
    m for m in sys.modules
    if m == "httpx" or m.startswith(("httpx.", "notesmcp.sources", "notesmcp.adapters"))
)
print(heavy)
sys.exit(1 if heavy else 0)
"""


def _js_sources() -> dict[str, str]:
    block = re.search(r"var SOURCES = \{(.*?)\};", DS_JS, re.S)
    assert block
    return dict(re.findall(r'(\w+): \["[^"]+", "([A-Z0-9]{2})"\]', block.group(1)))


def _js_hide_ref() -> set[str]:
    block = re.search(r"var HIDE_REF = \{([^}]*)\};", DS_JS)
    assert block
    return set(re.findall(r"(\w+): 1", block.group(1)))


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
    assert set(lookup.names()) == {member.value for member in SourceName}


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
    from notesmcp.sources import blob

    assert blob.DROPBOX_CREDENTIAL_SCHEMA is SPECS["dropbox"].credentials
    assert blob.S3_CREDENTIAL_SCHEMA is SPECS["s3"].credentials
    assert blob.GDRIVE_CREDENTIAL_SCHEMA is SPECS["gdrive"].credentials


@pytest.mark.parametrize("name", IDS)
def test_stale_secs_equal_the_settings_default(name: str) -> None:
    setting = f"{lookup.family(name)}_stale_secs"
    assert SPECS[name].sync.stale_secs == Settings.model_fields[setting].default


@pytest.mark.parametrize("name", IDS)
def test_ratelimit_floor_equals_the_settings_default(name: str) -> None:
    field = Settings.model_fields.get(f"{name}_ratelimit_floor")
    assert SPECS[name].sync.ratelimit_floor == (field.default if field else 0)


@pytest.mark.parametrize("name", IDS)
def test_short_code_equals_ds_js(name: str) -> None:
    assert SPECS[name].display.short_code == _js_sources()[name]


def test_ds_js_lists_exactly_the_registry() -> None:
    assert set(_js_sources()) == set(IDS)


def test_hide_ref_equals_ds_js() -> None:
    assert {s.name for s in BUILTINS if s.display.hide_ref} == _js_hide_ref()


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
    with_webhook = {s.name: s.webhook for s in BUILTINS if s.webhook is not None}
    assert set(with_webhook) == {"github"}
    assert with_webhook["github"] is not None
    assert with_webhook["github"].delivery_header in webhooks._DELIVERY_HEADERS
    # The secret is declared exactly where a webhook is accepted.
    declares_secret = {
        s.name for s in BUILTINS if any(f.key == "webhook_secret" for f in s.credentials.fields)
    }
    assert declares_secret == set(with_webhook)


def test_titles_equal_the_old_registry() -> None:
    assert {s.name: s.title for s in BUILTINS} == {
        "local": "Local",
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
    lookup.validate_registry(BUILTINS)


def test_a_duplicate_name_is_refused() -> None:
    with pytest.raises(ConfigError, match="twice"):
        lookup.validate_registry((*BUILTINS, _fake(), _fake(display=Display(short_code="F2"))))


def test_a_duplicate_short_code_is_refused() -> None:
    with pytest.raises(ConfigError, match="short_code 'GH'"):
        lookup.validate_registry((*BUILTINS, _fake(display=Display(short_code="GH"))))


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
