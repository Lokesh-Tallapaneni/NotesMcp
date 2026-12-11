"""How many pre-migration backups are kept is a setting, and the newest ones are the ones kept."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings
from tests.databases import make_cache
from tests.production.test_migration_upgrade import _make_old_database

pytestmark = pytest.mark.sqlite_only(
    reason="copies the SQLite file before a migration; a Postgres host keeps its own backups"
)


async def _upgrade(tmp_path: Path, *, keep: int | None, older: int) -> list[Path]:
    migrations = tmp_path / "old_migrations"
    migrations.mkdir()
    db = tmp_path / "notes.db"
    await _make_old_database(db, migrations)
    for n in range(older):
        (tmp_path / f"notes.db.pre-migrate-v9-2020010{n}T000000000000.bak").write_bytes(b"old")
    kwargs = {} if keep is None else {"keep_migration_backups": keep}
    cache = make_cache(str(db), **kwargs)  # type: ignore[arg-type]
    await cache.open()
    try:
        await cache.migrate()
    finally:
        await cache.close()
    return sorted(tmp_path.glob("notes.db.pre-migrate-*.bak"))


async def test_the_newest_backups_are_kept_up_to_the_setting(tmp_path: Path) -> None:
    names = [p.name for p in await _upgrade(tmp_path, keep=2, older=5)]
    assert len(names) == 2
    assert any("-2020" not in n for n in names), "the backup just made is kept"
    assert [n.rsplit("-", 1)[-1] for n in names if "-2020" in n] == ["20200104T000000000000.bak"]
    assert (tmp_path / "notes.db").exists()


async def test_without_a_setting_three_backups_are_kept(tmp_path: Path) -> None:
    assert len(await _upgrade(tmp_path, keep=None, older=5)) == 3


async def test_a_larger_setting_keeps_more(tmp_path: Path) -> None:
    assert len(await _upgrade(tmp_path, keep=10, older=5)) == 6


def test_the_setting_defaults_to_three_and_can_be_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTESMCP_MIGRATION_BACKUPS_KEEP", raising=False)
    assert Settings().migration_backups_keep == 3
    monkeypatch.setenv("NOTESMCP_MIGRATION_BACKUPS_KEEP", "7")
    assert Settings().migration_backups_keep == 7


@pytest.mark.parametrize("bad", ["0", "-1", "51"])
def test_a_setting_outside_one_to_fifty_is_refused(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    monkeypatch.setenv("NOTESMCP_MIGRATION_BACKUPS_KEEP", bad)
    with pytest.raises(ValidationError):
        Settings()


async def test_the_server_passes_the_setting_to_its_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "_cfg"))
    monkeypatch.setenv("NOTESMCP_MIGRATION_BACKUPS_KEEP", "7")
    service, _ = await build_service(Settings(sqlite_path=tmp_path / "notes.db"))
    assert service.cache._db._keep_migration_backups == 7  # type: ignore[attr-defined]


async def test_backups_are_ordered_by_time_not_by_the_version_in_their_name(tmp_path: Path) -> None:
    migrations = tmp_path / "old_migrations"
    migrations.mkdir()
    db = tmp_path / "notes.db"
    await _make_old_database(db, migrations)
    for version, day in ((8, 1), (9, 2), (10, 3), (11, 4)):
        stamp = f"2020010{day}T000000000000"
        (tmp_path / f"notes.db.pre-migrate-v{version}-{stamp}.bak").write_bytes(b"old")
    cache = make_cache(str(db), keep_migration_backups=3)
    await cache.open()
    try:
        await cache.migrate()
    finally:
        await cache.close()
    names = [p.name for p in tmp_path.glob("notes.db.pre-migrate-*.bak")]
    assert sorted(n.split("-")[2] for n in names if "-2020" in n) == ["v10", "v11"]
    assert len(names) == 3
