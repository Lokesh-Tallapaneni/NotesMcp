"""Updates: found, downloaded, checked against the signed manifest, then applied (or refused)."""

from __future__ import annotations

import asyncio
import os
import stat
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

from notesmcp.core.errors import ReleaseVerificationError
from notesmcp.desktop.updates import (
    Updater,
    _version_key,
    fetch_release_file,
    manifest_name,
    unsafe_folder,
)
from notesmcp.security.release_manifest import (
    build_manifest,
    new_signing_key,
    public_key_of,
    sign_manifest,
)

FILE = "NotesMCP-1.3.0-full.nupkg"


@dataclass
class _Asset:
    FileName: str
    Version: str


@dataclass
class _Info:
    TargetFullRelease: _Asset


@dataclass
class _FakeManager:
    packages: Path
    body: bytes
    offered: str | None = "1.3.0"
    applied: list[tuple[str, bool]] = field(default_factory=list)

    def get_current_version(self) -> str:
        return "1.2.0"

    def check_for_updates(self) -> _Info | None:
        return _Info(_Asset(FILE, self.offered)) if self.offered else None

    def download_updates(self, info: _Info) -> None:
        self.packages.mkdir(parents=True, exist_ok=True)
        (self.packages / info.TargetFullRelease.FileName).write_bytes(self.body)

    def get_update_pending_restart(self) -> _Asset | None:
        return _Asset(FILE, "1.3.0") if (self.packages / FILE).exists() else None

    def wait_exit_then_apply_updates(
        self, update: object, silent: bool = False, restart: bool = True
    ) -> None:
        self.applied.append((FILE, restart))


@pytest.fixture
def key() -> bytes:
    return new_signing_key()


def _feed(
    tmp_path: Path, key: bytes, body: bytes = b"the real package", *, version: str = "1.3.0"
) -> Path:
    feed = tmp_path / "feed"
    feed.mkdir(parents=True, exist_ok=True)
    (feed / FILE).write_bytes(body)
    signed = sign_manifest(build_manifest({FILE: feed / FILE}, version=version), key)
    (feed / manifest_name()).write_bytes(signed)
    return feed


def _updater(
    tmp_path: Path, key: bytes, manager: _FakeManager, *, headless: bool = False
) -> tuple[Updater, list[str]]:
    exits: list[str] = []
    updater = Updater(
        source=str(_feed(tmp_path, key)),
        public_key=public_key_of(key),
        manager=manager,
        packages_dir=manager.packages,
        headless=headless,
        on_exit=lambda: exits.append("exit"),
    )
    return updater, exits


async def test_no_newer_release_means_no_chip(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"", offered=None)
    updater, _ = _updater(tmp_path, key, manager)
    status = await updater.check()
    assert status.version is None and status.current == "1.2.0" and status.checked_at


async def test_a_verified_download_is_ready_to_install(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager)
    status = await updater.check()
    assert (status.version, status.downloaded, status.refused) == ("1.3.0", True, None)
    assert updater.status() == status
    await updater.apply()
    assert manager.applied == [(FILE, True)] and exits == ["exit"]


async def test_a_tampered_download_is_refused_and_removed(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"something else")
    updater, exits = _updater(tmp_path, key, manager)
    status = await updater.check()
    assert status.downloaded is False
    assert status.refused == f"{FILE} differs from the signed release manifest"
    assert not (manager.packages / FILE).exists()
    with pytest.raises(Exception, match="no verified update"):
        await updater.apply()
    assert manager.applied == [] and exits == []


async def test_a_manifest_from_another_key_is_refused(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, _ = _updater(tmp_path, new_signing_key(), manager)
    updater._public_key = public_key_of(key)  # the app trusts a different key
    status = await updater.check()
    assert status.refused == "the release manifest is not signed by the NotesMCP release key"


async def test_a_missing_manifest_is_refused(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, _ = _updater(tmp_path, key, manager)
    (tmp_path / "feed" / manifest_name()).unlink()
    status = await updater.check()
    assert status.refused is not None and "release manifest" in status.refused


async def test_headless_applies_without_restarting_itself(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager, headless=True)
    await updater.check()
    await updater.apply()
    assert manager.applied == [(FILE, False)], "systemd starts the new one"
    assert exits == ["exit"]


async def test_at_start_only_a_verified_download_is_applied(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, _exits = _updater(tmp_path, key, manager)
    await updater.check()
    assert updater.apply_verified_at_start() is True and manager.applied == [(FILE, True)]

    planted = _FakeManager(tmp_path / "other", b"never checked")
    planted.download_updates(_Info(_Asset(FILE, "1.3.0")))
    other, _ = _updater(tmp_path / "x", key, planted)
    assert other.apply_verified_at_start() is False
    assert planted.applied == [] and not (planted.packages / FILE).exists()


async def test_checks_do_not_overlap(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, _ = _updater(tmp_path, key, manager)
    first, second = await asyncio.gather(updater.check(), updater.check())
    assert first == second


async def test_tick_checks_daily_and_a_server_installs_at_its_hour(
    tmp_path: Path, key: bytes
) -> None:
    from datetime import datetime

    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager, headless=True)
    await updater.tick(datetime(2026, 12, 10, 13, 0))
    first = updater.status().checked_at
    assert updater.status().downloaded and manager.applied == [], "not its hour yet"
    await updater.tick(datetime(2026, 12, 10, 13, 15))
    assert updater.status().checked_at == first, "one check a day"
    await updater.tick(datetime(2026, 12, 11, 4, 0))
    assert manager.applied == [(FILE, False)] and exits == ["exit"]


async def test_the_desktop_app_never_installs_on_its_own_from_tick(
    tmp_path: Path, key: bytes
) -> None:
    from datetime import datetime

    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager)
    await updater.tick(datetime(2026, 12, 11, 4, 0))
    assert updater.status().downloaded and manager.applied == [] and exits == []


def _service_updater(
    tmp_path: Path, key: bytes, manager: _FakeManager, apply_now: object
) -> tuple[Updater, list[str]]:
    exits: list[str] = []
    updater = Updater(
        source=str(_feed(tmp_path, key)),
        public_key=public_key_of(key),
        manager=manager,
        packages_dir=manager.packages,
        headless=True,
        on_exit=lambda: exits.append("exit"),
        apply_now=apply_now,  # type: ignore[arg-type]
    )
    return updater, exits


async def test_a_service_installs_before_it_exits_so_systemd_starts_the_new_version(
    tmp_path: Path, key: bytes
) -> None:
    # systemd kills what is left in the unit when the main process exits: the install must
    # finish first, and the app must not start itself (systemd does).
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    installed: list[Path] = []
    updater, exits = _service_updater(tmp_path, key, manager, installed.append)
    await updater.check()
    await updater.apply()
    assert installed == [manager.packages / FILE] and exits == ["exit"]
    assert manager.applied == []


async def test_a_service_that_cannot_install_keeps_serving_and_says_why(
    tmp_path: Path, key: bytes
) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")

    def fails(package: Path) -> None:
        raise OSError("UpdateNix exited with 1")

    updater, exits = _service_updater(tmp_path, key, manager, fails)
    await updater.check()
    await updater.apply()
    assert exits == [] and not updater.status().downloaded
    assert updater.status().error == "the update could not be installed: UpdateNix exited with 1"
    assert not (manager.packages / FILE).exists(), "not retried at every start"


async def test_a_pending_update_at_service_start_never_starts_a_second_copy(
    tmp_path: Path, key: bytes
) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    installed: list[Path] = []
    first, _ = _service_updater(tmp_path, key, manager, installed.append)
    await first.check()
    again, exits = _service_updater(tmp_path, key, manager, installed.append)
    assert again.apply_verified_at_start()
    assert installed == [manager.packages / FILE] and manager.applied == [] and exits == ["exit"]


async def test_the_desktop_app_restarts_itself_after_a_pending_update(
    tmp_path: Path, key: bytes
) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    first, _ = _updater(tmp_path, key, manager)
    await first.check()
    again, _ = _updater(tmp_path, key, manager)
    assert again.apply_verified_at_start()
    assert manager.applied == [(FILE, True)]


async def test_a_manifest_signed_for_an_older_release_is_refused(
    tmp_path: Path, key: bytes
) -> None:
    # The feed calls an old signed release 1.3.0 to roll the install back.
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, _ = _updater(tmp_path, key, manager)
    _feed(tmp_path, key, version="1.1.0")
    status = await updater.check()
    assert status.refused == "the release manifest is for 1.1.0, not the offered 1.3.0"
    assert not (manager.packages / FILE).exists() and status.downloaded is False


async def test_a_release_that_is_not_newer_is_refused(tmp_path: Path, key: bytes) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package", offered="1.2.0")
    updater, _ = _updater(tmp_path, key, manager)
    _feed(tmp_path, key, version="1.2.0")
    status = await updater.check()
    assert status.refused == "1.2.0 is not newer than the running 1.2.0"


async def test_a_package_swapped_after_the_check_is_not_installed(
    tmp_path: Path, key: bytes
) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager)
    assert (await updater.check()).downloaded
    (manager.packages / FILE).write_bytes(b"swapped in later")
    await updater.apply()
    assert manager.applied == [] and exits == []
    assert updater.status().refused == f"{FILE} differs from the signed release manifest"
    assert not (manager.packages / FILE).exists()


async def test_a_server_rechecks_the_package_at_its_install_hour(
    tmp_path: Path, key: bytes
) -> None:
    manager = _FakeManager(tmp_path / "packages", b"the real package")
    updater, exits = _updater(tmp_path, key, manager, headless=True)
    await updater.check()
    (manager.packages / FILE).write_bytes(b"swapped in later")
    await updater.tick(datetime(2026, 12, 18, 4, 0, tzinfo=UTC))
    assert manager.applied == [] and exits == []


def _stat(uid: int, mode: int) -> os.stat_result:
    return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))


@pytest.mark.parametrize(
    ("uid", "mode", "unsafe"),
    [
        (1000, stat.S_IFDIR | 0o700, False),
        (1000, stat.S_IFDIR | 0o755, False),
        (0, stat.S_IFDIR | 0o755, False),
        (1000, stat.S_IFDIR | 0o775, True),  # the group may swap the package
        (1000, stat.S_IFDIR | 0o777, True),
        (0, stat.S_IFDIR | stat.S_ISVTX | 0o777, False),  # /var/tmp: others cannot touch ours
        (2000, stat.S_IFDIR | 0o755, True),  # another user owns it and may rename what is in it
    ],
)
def test_a_folder_another_user_can_change_is_unsafe(uid: int, mode: int, unsafe: bool) -> None:
    assert unsafe_folder(_stat(uid, mode), 1000) is unsafe


def test_a_plain_http_feed_is_refused_before_any_request() -> None:
    with pytest.raises(ReleaseVerificationError, match="must use https"):
        fetch_release_file("http://updates.example.com/feed", "1.3.0", "x.nupkg")


def test_a_pre_release_comes_before_its_release() -> None:
    assert _version_key("1.3.0-beta.1") < _version_key("1.3.0") < _version_key("1.10.0")
