"""Updates through Velopack, trusted only when the signed release manifest vouches for them.

Velopack finds and downloads the package; before anything is installed its SHA-256 is checked
against the release manifest, whose Ed25519 signature must come from the key built into the app.
A package that fails is deleted and the reason is shown; it is never installed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from urllib.parse import urlsplit

import httpx

from notesmcp.core.errors import ConflictError, ReleaseVerificationError
from notesmcp.core.updates import UpdateStatus
from notesmcp.desktop.release_info import ReleaseInfo, load_release_info
from notesmcp.security.release_manifest import verify_file, verify_manifest

logger = logging.getLogger(__name__)

# Velopack installs into %LocalAppData%\<PACK_ID> and its uninstaller deletes that folder whole, so
# it must never be the data folder %LocalAppData%\notesmcp (Windows folder names ignore case).
PACK_ID: Final[str] = "NotesMCP.App"
CHECK_EVERY: Final[timedelta] = timedelta(hours=24)
_FETCH_TIMEOUT: Final[float] = 30.0


def manifest_name(platform: str = sys.platform) -> str:
    """Windows and Linux packages share a GitHub release, so each has its own manifest."""
    return f"release-manifest-{'win' if platform == 'win32' else 'linux'}.json"


def _is_github(source: str) -> bool:
    return source.startswith("https://github.com/")


_LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


def _require_https(url: str) -> None:
    """Plain http is only for a test feed on this computer: anyone on the path could change it."""
    parts = urlsplit(url)
    if parts.scheme == "http" and parts.hostname not in _LOOPBACK_HOSTS:
        raise ReleaseVerificationError(f"the update source must use https, not {url}")


def fetch_release_file(source: str, version: str, name: str) -> bytes:
    """A file of release ``version`` from the update source: a folder, an http feed or GitHub."""
    what = "the release manifest" if name.startswith("release-manifest") else name
    if not source.startswith(("http://", "https://")):
        try:
            return (Path(source) / name).read_bytes()
        except OSError as exc:
            raise ReleaseVerificationError(f"{what} is missing from the release ({exc})") from exc
    base = source.rstrip("/")
    url = f"{base}/releases/download/v{version}/{name}" if _is_github(source) else f"{base}/{name}"
    _require_https(url)
    response = httpx.get(url, follow_redirects=True, timeout=_FETCH_TIMEOUT)
    _require_https(str(response.url))  # a redirect may not drop to plain http either
    if response.status_code == 404:
        raise ReleaseVerificationError(f"{what} is missing from the release")
    response.raise_for_status()
    return response.content


def _version_key(version: str) -> tuple[tuple[int, ...], int, str]:
    """SemVer order: numbers first, and a pre-release (``1.3.0-beta.1``) before its release."""
    core, _, pre = version.partition("+")[0].partition("-")
    try:
        numbers = tuple(int(part) for part in core.split("."))
    except ValueError as exc:
        raise ReleaseVerificationError(f"{version!r} is not a release version") from exc
    return numbers, 0 if pre else 1, pre


def require_newer_release(manifest: Mapping[str, Any], offered: str, current: str) -> None:
    """Refuse a manifest signed for another release, and any release that is not newer.

    The feed names the version; only the manifest's is signed, so a feed cannot pass an older
    signed release off as new and roll the install back.
    """
    signed = str(manifest["version"])
    if signed != offered:
        raise ReleaseVerificationError(
            f"the release manifest is for {signed}, not the offered {offered}"
        )
    if _version_key(signed) <= _version_key(current):
        raise ReleaseVerificationError(f"{signed} is not newer than the running {current}")


def unsafe_folder(info: os.stat_result, uid: int) -> bool:
    """Whether someone else could swap a file in this folder: owned by another user, or open to
    writes by group or others (a sticky folder such as /tmp keeps their hands off our files)."""
    if info.st_uid not in (uid, 0):
        return True
    shared = info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
    return bool(shared) and not info.st_mode & stat.S_ISVTX


def secure_packages_dir(packages: Path) -> None:
    """Close this account's package folders to others, then refuse any folder above them that
    another user could change between the check and the install (POSIX only)."""
    if sys.platform == "win32":
        return  # %LocalAppData% is the user's own
    uid = os.getuid()
    for folder in (packages, packages.parent):
        if folder.exists() and folder.stat().st_uid == uid:
            folder.chmod(0o700)
    for folder in (packages, *packages.parents):
        if folder.exists() and unsafe_folder(folder.stat(), uid):
            raise ReleaseVerificationError(f"other users can change {folder}")


def default_packages_dir() -> Path:
    """Where Velopack keeps downloaded packages for an installed build."""
    if sys.platform == "win32":  # %LocalAppData%\NotesMCP.App\current\NotesMCP.exe
        return Path(sys.executable).resolve().parent.parent / "packages"
    return Path("/var/tmp/velopack") / PACK_ID / "packages"


class Updater:
    """One update channel: check, verify, apply. Velopack's calls block, so they run in threads."""

    def __init__(
        self,
        *,
        source: str,
        public_key: str,
        manager: Any,
        packages_dir: Path,
        headless: bool,
        on_exit: Callable[[], None],
        apply_hour: int = 4,
        apply_now: Callable[[Path], None] | None = None,
    ) -> None:
        self._source = source
        self._public_key = public_key
        self._manager = manager
        self._packages = packages_dir
        self._headless = headless
        self._on_exit = on_exit
        self._apply_hour = apply_hour
        # A service installs in-process (see ``_install``); None leaves it to Velopack's restart.
        self._apply_now = apply_now
        self._status = UpdateStatus(current=str(manager.get_current_version()))
        self._ready: Any = None  # the verified Velopack asset
        self._running: asyncio.Task[UpdateStatus] | None = None

    @classmethod
    def for_install(
        cls, info: ReleaseInfo, *, headless: bool, on_exit: Callable[[], None], apply_hour: int
    ) -> Updater | None:
        """The updater of an installed build, or None (no source, or not installed by Velopack)."""
        if not info.update_source:
            return None
        try:
            import velopack

            source: Any = (
                velopack.GithubSource(info.update_source)
                if _is_github(info.update_source)
                else info.update_source
            )
            manager = velopack.UpdateManager(source)
        except Exception as exc:  # velopack raises a plain Exception when the app is not installed
            logger.info("updates are off: %s", exc)
            return None
        return cls(
            source=info.update_source,
            public_key=info.public_key,
            manager=manager,
            packages_dir=default_packages_dir(),
            headless=headless,
            on_exit=on_exit,
            apply_hour=apply_hour,
            apply_now=_run_update_binary if headless and sys.platform != "win32" else None,
        )

    def status(self) -> UpdateStatus:
        return self._status

    @property
    def _saved_manifest(self) -> Path:
        return self._packages / f"verified-{manifest_name()}"

    def _fetch_manifest(self, version: str) -> bytes:
        return fetch_release_file(self._source, version, manifest_name())

    def _check_blocking(self) -> UpdateStatus:
        now = datetime.now(UTC)
        current = self._status.current
        try:
            info = self._manager.check_for_updates()
        except Exception as exc:  # offline, feed missing: shown, and the next check tries again
            logger.warning("update check failed: %s", exc)
            return UpdateStatus(current=current, checked_at=now, error=str(exc))
        if info is None:
            self._ready = None
            return UpdateStatus(current=current, checked_at=now)
        asset = info.TargetFullRelease
        version = str(asset.Version)
        try:
            signed = self._fetch_manifest(version)
            manifest = verify_manifest(signed, self._public_key)
            require_newer_release(manifest, version, current)
            self._manager.download_updates(info)
            secure_packages_dir(self._packages)
            verify_file(manifest, asset.FileName, self._packages / asset.FileName)
        except ReleaseVerificationError as exc:
            logger.error("update %s refused: %s", version, exc.reason)
            (self._packages / asset.FileName).unlink(missing_ok=True)
            self._ready = None
            return UpdateStatus(
                current=current, checked_at=now, version=version, refused=exc.reason
            )
        except Exception as exc:  # a failed download is retried by the next check
            logger.warning("update %s download failed: %s", version, exc)
            return UpdateStatus(current=current, checked_at=now, version=version, error=str(exc))
        self._saved_manifest.write_bytes(signed)
        self._ready = info
        return UpdateStatus(current=current, checked_at=now, version=version, downloaded=True)

    async def check(self) -> UpdateStatus:
        """Look for a newer release and download it; overlapping calls share one check."""
        if self._running is None or self._running.done():
            self._running = asyncio.create_task(asyncio.to_thread(self._check_blocking))
        self._status = await asyncio.shield(self._running)
        return self._status

    async def apply(self) -> None:
        """Install the verified download and exit; Velopack restarts the app (desktop only)."""
        if self._ready is None:
            raise ConflictError("no verified update to install", details={"reason": "no_update"})
        await asyncio.to_thread(self._install, self._ready)

    def _verified_again(self, name: str) -> bool:
        """Check the package against its signed manifest once more, just before it installs."""
        package = self._packages / name
        try:
            secure_packages_dir(self._packages)
            manifest = verify_manifest(self._saved_manifest.read_bytes(), self._public_key)
            require_newer_release(manifest, str(manifest["version"]), self._status.current)
            verify_file(manifest, name, package)
        except (OSError, ReleaseVerificationError) as exc:
            reason = exc.reason if isinstance(exc, ReleaseVerificationError) else str(exc)
            logger.error("update %s not installed: %s", name, reason)
            package.unlink(missing_ok=True)
            self._ready = None
            self._status = replace(self._status, downloaded=False, refused=reason)
            return False
        return True

    def _install(self, asset: Any) -> bool:
        """Install ``asset`` and exit; False (and still running) when it was refused or a service
        could not install it."""
        # ``asset`` is an UpdateInfo after a check, a VelopackAsset when pending at start.
        name = getattr(asset, "TargetFullRelease", asset).FileName
        if not self._verified_again(name):
            return False
        if self._apply_now is None:
            self._manager.wait_exit_then_apply_updates(
                asset, silent=self._headless, restart=not self._headless
            )
            self._on_exit()
            return True
        # systemd stops whatever is left in the unit once this process exits, so the install
        # finishes before the exit, and systemd (not Velopack) starts the new version.
        package = self._packages / name
        try:
            self._apply_now(package)
        except (OSError, subprocess.SubprocessError) as exc:
            logger.error("update %s not installed: %s", name, exc)
            package.unlink(missing_ok=True)  # otherwise every start would try it again
            self._ready = None
            self._status = replace(
                self._status, downloaded=False, error=f"the update could not be installed: {exc}"
            )
            return False
        self._on_exit()
        return True

    def apply_verified_at_start(self) -> bool:
        """Install a download left from the last run, only if it still matches its signed list."""
        pending = self._manager.get_update_pending_restart()
        if pending is None:
            return False
        return self._install(pending)

    async def tick(self, now: datetime) -> None:
        """Check once a day; a headless server installs at ``apply_hour`` (local time)."""
        checked = self._status.checked_at
        if checked is None or datetime.now(UTC) - checked >= CHECK_EVERY:
            await self.check()
        if self._headless and self._ready is not None and now.hour == self._apply_hour:
            await self.apply()


def _run_update_binary(package: Path) -> None:
    """Velopack's updater beside this program, waited for (Linux: it replaces the AppImage)."""
    updater = Path(sys.executable).with_name("UpdateNix")
    subprocess.run(
        [str(updater), "apply", "--silent", "--norestart", "--package", str(package)],
        check=True,
        timeout=600,
    )


def make_updater(*, headless: bool, on_exit: Callable[[], None], apply_hour: int) -> Updater | None:
    """The updater of this build, or None from a source checkout or an uninstalled copy."""
    info = load_release_info()
    if info is None:
        return None
    return Updater.for_install(info, headless=headless, on_exit=on_exit, apply_hour=apply_hour)


def install_pending_update(*, headless: bool, apply_hour: int) -> bool:
    """At start, before the server: install a verified download from the last run (then exit)."""
    updater = make_updater(headless=headless, on_exit=lambda: None, apply_hour=apply_hour)
    return updater is not None and updater.apply_verified_at_start()


__all__ = [
    "CHECK_EVERY",
    "PACK_ID",
    "Updater",
    "default_packages_dir",
    "install_pending_update",
    "make_updater",
    "manifest_name",
]
