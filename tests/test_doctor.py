from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.doctor import run_doctor
from tests.legacy_standalone_db import make_standalone_app_database


async def test_doctor_redacts_and_runs_migrate(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "doctor.db"))
    rc = await run_doctor()
    out = capsys.readouterr().out
    assert rc == 0
    assert "sqlite_path" in out
    assert "version" in out
    assert "idempotency_ttl_days: 30" in out


async def test_doctor_shows_the_server_time_zone(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "doctor.db"))
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Asia/Kolkata")
    assert await run_doctor() == 0
    assert "  timezone: Asia/Kolkata" in capsys.readouterr().out


# --- A2: the doctor inspects the database the server uses ------------------------------------


async def _tables(path: Path) -> set[str]:
    cache = UnifiedCache(path=str(path))
    await cache.open()
    try:
        return set(await cache.list_tables())
    finally:
        await cache.close()


async def test_s01_the_doctor_on_a_fresh_folder_leaves_a_database_the_server_can_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "fresh.db"
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert "== Database ==" in out and "schema versions: [1, 2" in out
    tables = await _tables(db)
    assert "items_search" in tables and "items_fts" not in tables
    cache = UnifiedCache(path=str(db))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(id="x", source="local", external_id=None, title="after doctor")
        assert await cache.count_items() == 1
    finally:
        await cache.close()


async def test_s02_running_the_doctor_twice_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "twice.db"))
    assert await run_doctor() == 0
    first = [ln for ln in capsys.readouterr().out.splitlines() if "schema versions" in ln]
    assert await run_doctor() == 0
    second = [ln for ln in capsys.readouterr().out.splitlines() if "schema versions" in ln]
    assert first == second and first


async def test_s03_the_doctor_leaves_existing_data_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "live.db"
    cache = UnifiedCache(path=str(db))
    await cache.open()
    await cache.migrate()
    await cache.upsert_item(id="a", source="local", external_id=None, title="alpha")
    await cache.upsert_item(id="b", source="local", external_id=None, title="beta")
    conn = cache._require_conn()

    async def snapshot() -> list[int]:
        out = []
        for table in ("items", "item_changes", "tags", "items_search"):
            async with conn.execute(f"SELECT count(*) FROM {table}") as cur:
                out.append((await cur.fetchone())[0])
        return out

    before = await snapshot()
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    assert await run_doctor() == 0
    assert await snapshot() == before
    await cache.close()


async def test_s04_a_database_that_began_as_the_standalone_app_is_repaired_and_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "legacy.db"
    await make_standalone_app_database(db)
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert "cannot take a write" not in out
    assert "OK" in out.splitlines()[-1]


async def test_s05_a_postgres_backend_still_goes_through_its_adapter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[str] = []

    class _FakeAdapter:
        async def list_schema_versions(self) -> list[int]:
            return [7]

        async def close(self) -> None:
            opened.append("closed")

    async def _fake_build(settings: object) -> _FakeAdapter:
        opened.append("built")
        return _FakeAdapter()

    db = tmp_path / "unused.db"
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.setenv("NOTESMCP_POSTGRES_URL", "postgresql://u:p@127.0.0.1:5432/x")
    monkeypatch.setattr("notesmcp.doctor.build_adapter", _fake_build)
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert opened == ["built", "closed"] and "schema versions: [7]" in out
    assert "== Database ==" not in out and not db.exists()


async def test_a_remote_backend_checks_the_unified_database_not_a_legacy_adapter(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _must_not_build(settings: object) -> None:
        raise AssertionError("the legacy adapter must not be built for a remote backend")

    db = tmp_path / "remote.db"
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "tester")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNERS", "tester")
    monkeypatch.setattr("notesmcp.doctor.build_adapter", _must_not_build)
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert "== Database ==" in out and "schema versions: [1, 2" in out
    assert "items_search" in await _tables(db)


async def test_s06_an_unusable_path_is_one_readable_failure_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(blocker / "x.db"))
    assert await run_doctor() == 1
    out = capsys.readouterr().out
    assert "FAIL: cannot open or migrate the database at" in out
    assert "Traceback" not in out


async def test_s08_an_out_of_sync_search_index_still_fails_with_the_reindex_hint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "stale.db"
    cache = UnifiedCache(path=str(db))
    await cache.open()
    await cache.migrate()
    await cache.upsert_item(id="a", source="local", external_id=None, title="alpha")
    await cache._require_conn().execute("DELETE FROM items_search")
    await cache.close()
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    assert await run_doctor() == 1
    assert "search index is out of sync; run `notesmcp --reindex`" in capsys.readouterr().out


async def test_s10_the_doctor_as_a_real_process_leaves_a_database_the_server_can_write(
    tmp_path: Path,
) -> None:
    import os
    import subprocess
    import sys

    db = tmp_path / "process.db"
    env = {**os.environ, "NOTESMCP_SQLITE_PATH": str(db), "NOTESMCP_DISABLE_GATING": "1"}
    done = subprocess.run(
        [sys.executable, "-c", "from notesmcp.entrypoint import main; main()", "--doctor"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-400:]
    cache = UnifiedCache(path=str(db))
    await cache.open()
    await cache.migrate()
    try:
        await cache.upsert_item(id="y", source="local", external_id=None, title="after real doctor")
        assert await cache.count_items() == 1
    finally:
        await cache.close()


async def test_s06_credentials_saved_under_a_lost_master_key_are_reported_not_a_crash(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from notesmcp.credentials.store import CredentialStore
    from notesmcp.sources._catalog import get_source

    db = tmp_path / "lost.db"
    cache = UnifiedCache(path=str(db))
    await cache.open()
    await cache.migrate()
    old = CredentialStore(cache=cache, master_key="the-key-that-was-lost")
    for field in get_source("github").cls.CREDENTIAL_SCHEMA.required_fields():  # type: ignore[union-attr]
        await old.set("github", field.key, "old-secret")
    await cache.close()

    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(db))
    monkeypatch.setenv("NOTESMCP_SOURCES", "local,github")
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "the-key-made-after-losing-it")
    assert await run_doctor() == 1
    out = capsys.readouterr().out
    assert "github: FAIL" in out and "master key" in out and "enter them again" in out


def _doctor_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "doctor.db"))
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(config))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    return config


async def test_s07_the_doctor_says_where_the_master_key_is_and_to_keep_a_copy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _doctor_env(tmp_path, monkeypatch)
    (config / "master.key").write_text("a-secret-value-that-must-not-be-printed", encoding="utf-8")
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert "== Master key ==" in out
    assert str(config / "master.key") in out
    assert "copy" in out and "cannot be read" in out
    assert "a-secret-value-that-must-not-be-printed" not in out


async def test_s08_the_doctor_names_the_environment_variable_when_it_holds_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _doctor_env(tmp_path, monkeypatch)
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "another-secret-value")
    assert await run_doctor() == 0
    out = capsys.readouterr().out
    assert "NOTESMCP_MASTER_KEY" in out and "another-secret-value" not in out


async def test_s09_the_doctor_never_creates_a_master_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _doctor_env(tmp_path, monkeypatch)
    assert await run_doctor() == 0
    assert "created the first time the server starts" in capsys.readouterr().out
    assert list(config.iterdir()) == []


def test_s10_a_backup_says_it_does_not_contain_the_master_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.entrypoint import main

    _doctor_env(tmp_path, monkeypatch)
    monkeypatch.chdir(tmp_path)
    main(["--backup", "copy.db"])
    out = capsys.readouterr().out
    assert "master.key" in out and "not in this backup" in out
    # A relative name says where the file went.
    assert f"backup written to {(tmp_path / 'copy.db').resolve()}" in out


@pytest.mark.parametrize(
    ("where", "says"),
    [("taken.db", "already exists"), ("no/such/dir/copy.db", "does not exist")],
)
def test_a_backup_mistake_is_one_error_line_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str, says: str
) -> None:
    from notesmcp.entrypoint import main

    _doctor_env(tmp_path, monkeypatch)
    (tmp_path / "taken.db").write_text("keep")
    with pytest.raises(SystemExit) as stopped:
        main(["--backup", str(tmp_path / where)])
    message = str(stopped.value.code)
    assert message.startswith("error: ") and says in message and "\n" not in message
    assert (tmp_path / "taken.db").read_text() == "keep"
