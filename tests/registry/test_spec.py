"""ProviderSpec validation: a malformed manifest fails loud with ConfigError at definition time."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry.spec import (
    CAPABILITY_VERBS,
    REMOTE_WRITES,
    WRITE_CAPABILITIES,
    Capability,
    Display,
    ProviderSpec,
    SourceKind,
    SyncPolicy,
    WebhookSpec,
)


class _FakeSource:
    name = "fake"
    is_remote = True
    CREDENTIAL_SCHEMA = CredentialSchema(source="fake", title="Fake", fields=())


def _load() -> type[Any]:
    return _FakeSource


def _schema(name: str = "fake", *, secret_env: str | None = None) -> CredentialSchema:
    fields = (
        CredentialField(
            key="token",
            env_var=secret_env or f"NOTESMCP_{name.upper()}_TOKEN",
            label="Token",
            kind="secret",
            required=True,
        ),
        CredentialField(
            key="webhook_secret",
            env_var=f"NOTESMCP_{name.upper()}_WEBHOOK_SECRET",
            label="Webhook secret",
            kind="secret",
            required=False,
        ),
    )
    return CredentialSchema(source=name, title="Fake", fields=fields)


def _spec(**overrides: Any) -> ProviderSpec:
    values: dict[str, Any] = {
        "name": "fake",
        "title": "Fake",
        "display": Display(short_code="FK"),
        "credentials": _schema(),
        "load_source": _load,
        "sync": SyncPolicy(stale_secs=600, ratelimit_floor=0),
    }
    values.update(overrides)
    return ProviderSpec(**values)


def test_a_valid_spec_builds() -> None:
    spec = _spec(capabilities=frozenset({Capability.MARK_DONE}))
    assert spec.name == "fake"
    assert spec.load_source() is _FakeSource


@pytest.mark.parametrize("name", ["", "a", "Fake", "1fake", "fa-ke", "fake name", "x" * 25])
def test_a_bad_name_is_refused(name: str) -> None:
    with pytest.raises(ConfigError, match="name"):
        _spec(name=name, credentials=_schema("fake"))


@pytest.mark.parametrize("name", ["blob", "sqlite", "postgres", "all", "none"])
def test_a_reserved_name_is_refused(name: str) -> None:
    with pytest.raises(ConfigError, match="reserved"):
        _spec(name=name, credentials=_schema(name))


def test_the_credential_schema_must_name_the_provider() -> None:
    with pytest.raises(ConfigError, match="credentials"):
        _spec(credentials=_schema("other"))


def test_the_credential_schema_title_must_match() -> None:
    with pytest.raises(ConfigError, match="title"):
        _spec(credentials=replace(_schema(), title="Something else"))


@pytest.mark.parametrize("title", ["", " ", "x" * 41, "<b>Fake</b>", "Fa\nke"])
def test_a_bad_title_is_refused(title: str) -> None:
    with pytest.raises(ConfigError, match="title"):
        _spec(title=title, credentials=replace(_schema(), title=title))


def test_a_secret_env_var_outside_the_provider_prefix_is_refused() -> None:
    with pytest.raises(ConfigError, match="NOTESMCP_FAKE_"):
        _spec(credentials=_schema(secret_env="NOTESMCP_OTHER_TOKEN"))


@pytest.mark.parametrize("code", ["", "F", "fk", "FKX", "F-"])
def test_a_bad_short_code_is_refused(code: str) -> None:
    with pytest.raises(ConfigError, match="short_code"):
        _spec(display=Display(short_code=code))


def test_a_webhook_capability_needs_a_webhook_spec() -> None:
    with pytest.raises(ConfigError, match="webhook"):
        _spec(capabilities=frozenset({Capability.WEBHOOK}))


def test_a_webhook_spec_needs_the_webhook_capability() -> None:
    with pytest.raises(ConfigError, match="webhook"):
        _spec(webhook=WebhookSpec(delivery_header="x-fake-delivery"))


def test_a_webhook_secret_field_must_be_a_credential() -> None:
    with pytest.raises(ConfigError, match="secret_field"):
        _spec(
            capabilities=frozenset({Capability.WEBHOOK}),
            webhook=WebhookSpec(delivery_header="x-fake-delivery", secret_field="missing"),
        )


def test_a_webhook_delivery_header_is_lower_case() -> None:
    with pytest.raises(ConfigError, match="delivery_header"):
        WebhookSpec(delivery_header="X-Fake-Delivery")


def test_a_full_webhook_spec_builds() -> None:
    spec = _spec(
        capabilities=frozenset({Capability.WEBHOOK}),
        webhook=WebhookSpec(delivery_header="x-fake-delivery"),
    )
    assert spec.webhook is not None
    assert spec.webhook.secret_field == "webhook_secret"


@pytest.mark.parametrize(
    "policy", [{"stale_secs": -1, "ratelimit_floor": 0}, {"stale_secs": 0, "ratelimit_floor": -1}]
)
def test_a_negative_sync_policy_is_refused(policy: dict[str, int]) -> None:
    with pytest.raises(ConfigError, match="SyncPolicy"):
        SyncPolicy(**policy)


def test_a_sync_policy_has_no_silent_defaults() -> None:
    with pytest.raises(TypeError):
        SyncPolicy()  # type: ignore[call-arg]


def test_a_capability_must_be_a_capability() -> None:
    with pytest.raises(ConfigError, match="capabilit"):
        _spec(capabilities=frozenset({"mark_done"}))


def test_a_bad_family_is_refused() -> None:
    with pytest.raises(ConfigError, match="family"):
        _spec(family="Blob Family")


def test_a_provider_is_a_connected_service_unless_it_says_otherwise() -> None:
    assert _spec().kind is SourceKind.SERVICE


@pytest.mark.parametrize("capability", sorted(WRITE_CAPABILITIES))
def test_a_file_feed_that_declares_a_write_is_refused(capability: Capability) -> None:
    with pytest.raises(ConfigError, match=f"file feed.*{capability.value}"):
        _spec(kind=SourceKind.FILE_FEED, capabilities=frozenset({capability}))


def test_a_file_feed_may_declare_reads() -> None:
    spec = _spec(kind=SourceKind.FILE_FEED, capabilities=frozenset({Capability.COMMENT_READ}))
    assert spec.kind is SourceKind.FILE_FEED


def test_the_write_capabilities_are_exactly_those_whose_verbs_write() -> None:
    writes = {c for c, verbs in CAPABILITY_VERBS.items() if set(verbs) & set(REMOTE_WRITES)}
    assert writes == WRITE_CAPABILITIES
