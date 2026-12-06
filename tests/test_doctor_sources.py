"""Doctor probes each resolved source via the credentials/trial harness."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from notesmcp.aggregator.provider import HealthCheck
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore
from notesmcp.doctor import _check_sources, run_doctor

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine


def _make_fake_trial(
    outcomes: dict[str, HealthCheck],
) -> Callable[..., Coroutine[None, None, HealthCheck]]:
    async def _fake(
        name: str,
        creds: dict[str, str | None],
        *,
        cache: UnifiedCache,
        settings: object,
    ) -> HealthCheck:
        return outcomes[name]

    return _fake


def _set_github_backend_env(monkeypatch: pytest.MonkeyPatch, db: Path) -> None:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNER", "o")
    monkeypatch.setenv("NOTESMCP_GITHUB_REPO", "r")
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "tester")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNERS", "tester")


async def _prime_credentials(
    db_path: Path,
    master_key: str,
    entries: dict[str, dict[str, str]],
) -> None:
    cache = UnifiedCache(path=str(db_path))
    await cache.open()
    await cache.migrate()
    try:
        store = CredentialStore(cache=cache, master_key=master_key)
        for source, fields in entries.items():
            for k, v in fields.items():
                await store.set(source, k, v)
    finally:
        await cache.close()


async def test_check_sources_reports_per_source_and_returns_failure_count(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "doctor.db"
    _set_github_backend_env(monkeypatch, db)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")

    await _prime_credentials(
        db,
        "test-key",
        {"github": {"token": "ghp_x"}, "notion": {"token": "secret_y"}},
    )

    monkeypatch.setattr(
        "notesmcp.doctor._resolve_source_names",
        lambda settings: ["github", "notion"],
    )
    outcomes = {
        "github": HealthCheck(healthy=True, latency_ms=12, exc_class=None),
        "notion": HealthCheck(healthy=False, latency_ms=5, exc_class="ConfigError"),
    }
    monkeypatch.setattr(
        "notesmcp.doctor.trial_health_check",
        _make_fake_trial(outcomes),
    )

    failures = await _check_sources(Settings())
    out = capsys.readouterr().out

    assert failures == 1
    assert "github: ok (12ms)" in out
    assert "notion: FAIL: ConfigError" in out


async def test_check_sources_skips_when_credentials_locked(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_github_backend_env(monkeypatch, tmp_path / "doctor.db")
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "no-key-here"))

    async def _should_not_be_called(
        name: str,
        creds: dict[str, str | None],
        *,
        cache: UnifiedCache,
        settings: object,
    ) -> HealthCheck:
        raise AssertionError("trial_health_check must not run when store is locked")

    monkeypatch.setattr("notesmcp.doctor.trial_health_check", _should_not_be_called)

    failures = await _check_sources(Settings())
    out = capsys.readouterr().out

    assert failures == 0
    assert "credentials locked, skipping source health" in out


async def test_check_sources_marks_unconfigured_without_failing(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "doctor.db"
    _set_github_backend_env(monkeypatch, db)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")

    await _prime_credentials(db, "test-key", {"github": {"token": "ghp_x"}})

    monkeypatch.setattr(
        "notesmcp.doctor._resolve_source_names",
        lambda settings: ["github", "notion"],
    )
    outcomes = {"github": HealthCheck(healthy=True, latency_ms=3, exc_class=None)}
    monkeypatch.setattr(
        "notesmcp.doctor.trial_health_check",
        _make_fake_trial(outcomes),
    )

    failures = await _check_sources(Settings())
    out = capsys.readouterr().out

    assert failures == 0
    assert "github: ok (3ms)" in out
    assert "notion: not configured" in out


class _FakeSource:
    def __init__(self, check: HealthCheck) -> None:
        self.check = check
        self.calls = 0

    async def health_check(self) -> HealthCheck:
        self.calls += 1
        return self.check


def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "doctor.db"))
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")


async def test_local_storage_is_probed_through_health_check(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    fake = _FakeSource(HealthCheck(healthy=True, latency_ms=2, exc_class=None))

    async def _build(name: str, creds: dict[str, str | None], **_: object) -> _FakeSource:
        assert (name, creds) == ("local", {})
        return fake

    monkeypatch.setattr("notesmcp.credentials.trial._build_trial_source", _build)

    failures = await _check_sources(Settings())
    out = capsys.readouterr().out

    assert failures == 0
    assert fake.calls == 1
    assert "local: ok (2ms)" in out
    assert "skipping source health" not in out


async def test_the_default_setup_probes_every_registered_source(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.registry import lookup

    _clean_env(monkeypatch, tmp_path)
    await _prime_credentials(tmp_path / "doctor.db", "test-key", {"github": {"token": "t"}})
    seen: list[str] = []

    async def _trial(
        name: str, creds: dict[str, str | None], *, cache: UnifiedCache, settings: object
    ) -> HealthCheck:
        seen.append(name)
        return HealthCheck(healthy=name != "github", latency_ms=1, exc_class="HTTPError")

    monkeypatch.setattr("notesmcp.doctor.trial_health_check", _trial)

    failures = await _check_sources(Settings())
    out = capsys.readouterr().out

    assert seen == ["local", "github"]
    assert failures == 1
    for name in lookup.names():
        assert f"  {name}: " in out


async def test_the_postgres_store_skips_source_health(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clean_env(monkeypatch, tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.setenv("NOTESMCP_POSTGRES_URL", "postgresql://u@localhost/db")

    failures = await _check_sources(Settings())

    assert failures == 0
    assert "storage_backend=postgres, skipping source health" in capsys.readouterr().out
    assert not (tmp_path / "doctor.db").exists()


async def test_run_doctor_returns_nonzero_when_any_source_unhealthy(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = tmp_path / "doctor.db"
    _set_github_backend_env(monkeypatch, db)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "test-key")

    await _prime_credentials(db, "test-key", {"github": {"token": "ghp_x"}})

    outcomes = {"github": HealthCheck(healthy=False, latency_ms=1, exc_class="HTTPError")}
    monkeypatch.setattr(
        "notesmcp.doctor.trial_health_check",
        _make_fake_trial(outcomes),
    )

    rc = await run_doctor()
    out = capsys.readouterr().out

    assert rc == 1
    assert "github: FAIL: HTTPError" in out
    assert "1 source(s) unhealthy" in out


async def test_master_key_file_counts_as_unlocked(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The running server unlocks credentials from master.key; doctor must agree."""
    _set_github_backend_env(monkeypatch, tmp_path / "doctor.db")
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    (config_dir / "master.key").write_text("file-key", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(config_dir))

    await _check_sources(Settings())

    assert "credentials locked" not in capsys.readouterr().out


def test_every_source_secret_is_redacted_and_plain_fields_are_not() -> None:
    from notesmcp.doctor import _redact, secret_fields
    from notesmcp.services.sources import credential_schema_for
    from notesmcp.sources._registry import all_sources

    secrets = secret_fields()
    checked = 0
    for entry in all_sources():
        schema = credential_schema_for(entry.name, entry.cls)
        assert schema is not None
        for f in schema.fields:
            key = f.env_var.removeprefix("NOTESMCP_").lower()
            shown = _redact({key: "value-123"})[key]
            if f.kind == "secret":
                assert shown == "***" and key in secrets, f"{key} would print in clear"
                checked += 1
            else:
                assert shown == "value-123", f"{key} is not secret but was redacted"
    assert checked >= 4


def test_generic_secret_names_are_redacted() -> None:
    from notesmcp.doctor import _redact

    out = _redact({"token": "t", "postgres_url": "p", "web_port": 8765})
    assert out == {"token": "***", "postgres_url": "***", "web_port": 8765}
