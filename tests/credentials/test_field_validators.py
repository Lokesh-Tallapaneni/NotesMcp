"""Per-field credential validators: the shared public-host check and the S3 bucket and region."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.aggregator.registry import build_sources
from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError, CredentialValidationError, ValidationError
from notesmcp.credentials.schema import CredentialField, CredentialSchema, check_public_host
from notesmcp.credentials.store import CredentialStore
from notesmcp.credentials.trial import trial_health_check
from notesmcp.registry import lookup
from notesmcp.services.sources import save_credentials

_KEY = "test-key"
_S3 = {
    "bucket": "my-bucket",
    "region": "eu-west-1",
    "access_key_id": "AKIA",
    "secret_access_key": "secret",
    "key": None,
}


@pytest.mark.parametrize(
    "host", ["my-bucket.s3.amazonaws.com", "s3.eu-west-1.amazonaws.com", "a.b.example.org"]
)
def test_a_public_host_passes(host: str) -> None:
    check_public_host(host)


@pytest.mark.parametrize(
    "host",
    [
        "",
        "localhost",
        "single",
        "169.254.169.254",
        "10.0.0.1.",
        "a..b.example.com",
        "-a.example.com",
        "a-.example.com",
        "evil.example.com:80",
        "evil.example.com/x",
        "user@evil.example.com",
        "evil.example.com#",
        "[::1]",
        "printer.local",
        "db.internal",
        "router.home.arpa",
        "x" * 64 + ".example.com",
    ],
)
def test_a_private_or_malformed_host_is_refused(host: str) -> None:
    with pytest.raises(ValueError):
        check_public_host(host)


def test_only_the_s3_bucket_and_region_declare_validators() -> None:
    declared = {
        (spec.name, f.key)
        for spec in lookup.specs()
        for f in spec.credentials.fields
        if f.validate is not None
    }
    assert declared == {("s3", "bucket"), ("s3", "region")}


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("bucket", "evil.example.com#"),
        ("bucket", "a..b"),
        ("bucket", "UPPER"),
        ("region", "eu-west-1.evil.example.com/"),
        ("region", "eu_west"),
    ],
)
def test_a_bad_s3_value_is_a_field_error(key: str, value: str) -> None:
    schema = lookup.get("s3").credentials
    with pytest.raises(CredentialValidationError) as raised:
        schema.validate_values({**_S3, key: value})
    assert raised.value.field == key
    assert raised.value.details() == {"source": "s3", "field": key}
    assert value not in str(raised.value)


def test_blank_values_are_left_to_the_required_check() -> None:
    lookup.get("s3").credentials.validate_values({**_S3, "bucket": None, "region": ""})


def test_a_validator_must_raise_value_error_to_count() -> None:
    def boom(_value: str) -> None:
        raise RuntimeError("bug")

    schema = CredentialSchema(
        source="x",
        title="X",
        fields=(
            CredentialField(
                key="k", env_var="X_K", label="K", kind="text", required=False, validate=boom
            ),
        ),
    )
    with pytest.raises(RuntimeError):
        schema.validate_values({"k": "v"})


def test_the_s3_store_refuses_the_same_values() -> None:
    from notesmcp.adapters.blob.s3_store import _S3Store

    with pytest.raises(ConfigError, match="bucket name is not valid"):
        _S3Store(
            bucket="a..b", key="k", region="eu-west-1", access_key_id="a", secret_access_key="s"
        )


async def test_the_trial_path_refuses_before_any_request(tmp_path: Path) -> None:
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    try:
        with pytest.raises(CredentialValidationError) as raised:
            await trial_health_check(
                "s3", {**_S3, "bucket": "a..b"}, cache=cache, settings=Settings()
            )
        assert raised.value.field == "bucket"
    finally:
        await cache.close()


async def test_the_save_path_refuses_with_a_field_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", _KEY)
    for var in ("BUCKET", "REGION", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "KEY"):
        monkeypatch.delenv(f"NOTESMCP_S3_{var}", raising=False)
    trials: list[str] = []

    async def _trial(name: str, creds: object, *, cache: object, settings: object) -> object:
        trials.append(name)
        raise AssertionError("the provider must not be contacted")

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", _trial)
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    try:
        settings = Settings()
        store = CredentialStore(cache=cache, master_key=_KEY)
        sources = await build_sources(
            names=["local", "s3"], cache=cache, settings=settings, credential_store=store
        )
        agg = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        schema = lookup.get("s3").credentials
        with pytest.raises(ValidationError) as raised:
            await save_credentials(agg, schema, {**_S3, "key": "", "region": "eu-west-1/x"})
        assert raised.value.field == "region"
        assert trials == []
        assert await store.list_for("s3") == {}
    finally:
        await cache.close()
