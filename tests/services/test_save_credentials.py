"""A credential save stores every field or none, and cleans the submitted values itself."""

from __future__ import annotations

import pytest

from notesmcp.aggregator.provider import HealthCheck
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import AdapterError
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.services import sources as source_service
from tests.web.test_settings_source_credentials import _ENV_VARS, _GITHUB, _service


@pytest.fixture
async def agg(monkeypatch: pytest.MonkeyPatch) -> AggregatorService:
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    async def healthy(
        name: str, creds: dict[str, str], *, cache: object, settings: object
    ) -> HealthCheck:
        return HealthCheck(healthy=True, latency_ms=1, exc_class=None)

    monkeypatch.setattr("notesmcp.services.api_keys.trial_health_check", healthy)
    return await _service()


def _schema(agg: AggregatorService) -> CredentialSchema:
    schema = source_service.credential_schema_for("github", dict(agg.iter_sources())["github"])
    assert schema is not None
    return schema


async def test_a_failed_field_write_leaves_every_field_and_the_source_as_they_were(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await source_service.save_credentials(agg, _schema(agg), _GITHUB)
    store = agg.credential_store
    real_set = store.set
    writes: list[str] = []

    async def second_write_fails(source: str, key: str, value: str) -> None:
        writes.append(key)
        if len(writes) == 2:
            raise AdapterError(backend="sqlite", message="disk full")
        await real_set(source, key, value)

    rebuilt: list[str] = []

    async def record_rebuild(name: str) -> None:
        rebuilt.append(name)

    monkeypatch.setattr(store, "set", second_write_fails)
    monkeypatch.setattr(agg, "rebuild_source", record_rebuild)
    new_values = {"token": "ghp_new", "login": "other", "owners": "other"}
    with pytest.raises(AdapterError):
        await source_service.save_credentials(agg, _schema(agg), new_values)
    assert await store.list_for("github") == _GITHUB
    assert rebuilt == []


async def test_submitted_values_are_trimmed_and_a_blank_keeps_the_stored_one(
    agg: AggregatorService,
) -> None:
    await source_service.save_credentials(agg, _schema(agg), _GITHUB)
    await source_service.save_credentials(
        agg, _schema(agg), {"token": "  ghp_trimmed  ", "login": "   ", "unknown": "x"}
    )
    stored = await agg.credential_store.list_for("github")
    assert stored == {**_GITHUB, "token": "ghp_trimmed"}
