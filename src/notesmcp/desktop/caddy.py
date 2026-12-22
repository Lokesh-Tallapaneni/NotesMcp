"""Own domain: Caddy gets and renews the certificate and proxies to the public listener.

The pinned Caddy archive is published in each NotesMCP release beside the update packages, so a
packaged app downloads it from the same place and trusts it only when the release's signed
manifest vouches for it. From a source checkout, a Caddy you installed yourself is used.
"""

from __future__ import annotations

import contextlib
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import IO, Final

from notesmcp.core.errors import ConfigError
from notesmcp.desktop.release_info import ReleaseInfo, load_release_info
from notesmcp.desktop.updates import fetch_release_file, manifest_name
from notesmcp.security.release_manifest import verify_file, verify_manifest

logger = logging.getLogger(__name__)

# The Caddy release scripts/release.py publishes (its own SHA-512 list is checked at pack time).
CADDY_VERSION: Final[str] = "2.11.9"
CADDYFILE: Final[str] = "Caddyfile"
CADDY_LOG: Final[str] = "caddy.log"
_STOP_WAIT_SECS: Final[float] = 10.0

Fetch = Callable[[str, str, str], bytes]


def install_caddy(data_folder: Path) -> None:
    """Fetch and verify Caddy for an own domain, once, under ``data_folder``."""
    ensure_caddy(caddy_dir(data_folder), info=load_release_info())


def caddy_dir(data_folder: Path) -> Path:
    """Caddy's program, certificates and log, beside the database."""
    return data_folder / "caddy"


def archive_name(platform: str = sys.platform) -> str:
    """The Caddy archive's name in a NotesMCP release (and in its signed manifest)."""
    return "caddy-win.zip" if platform == "win32" else "caddy-linux.tar.gz"


def _program_name(platform: str = sys.platform) -> str:
    return "caddy.exe" if platform == "win32" else "caddy"


def _program_from(archive: bytes, platform: str = sys.platform) -> bytes:
    name = _program_name(platform)
    if platform == "win32":
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            return z.read(name)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as t:
        member: IO[bytes] | None = t.extractfile(name)
        if member is None:
            raise KeyError(name)
        return member.read()


def ensure_caddy(
    dest_dir: Path, *, info: ReleaseInfo | None, fetch: Fetch = fetch_release_file
) -> Path:
    """The Caddy program to run: fetched and checked once into ``dest_dir`` by a packaged app."""
    target = dest_dir / _program_name()
    if target.is_file():
        return target
    if info is None or not info.update_source:
        installed = shutil.which("caddy")
        if installed is None:
            raise ConfigError(
                "an own domain needs Caddy: install it (https://caddyserver.com/docs/install) "
                "or use a tunnel"
            )
        return Path(installed)
    name = archive_name()
    manifest = verify_manifest(
        fetch(info.update_source, info.version, manifest_name()), info.public_key
    )
    dest_dir.mkdir(parents=True, exist_ok=True)
    download = dest_dir / f"{name}.part"
    try:
        download.write_bytes(fetch(info.update_source, info.version, name))
        verify_file(manifest, name, download)  # refuses anything the release did not sign
        partial = target.with_suffix(".tmp")
        partial.write_bytes(_program_from(download.read_bytes()))
        partial.chmod(0o755)
        os.replace(partial, target)
    finally:
        download.unlink(missing_ok=True)
    logger.info("caddy_ready", extra={"path": str(target), "version": CADDY_VERSION})
    return target


def caddyfile(domain: str, upstream_port: int, *, internal_ca: bool) -> str:
    """Caddy's config: HTTPS for ``domain`` in front of the public listener (as in deploy/)."""
    options = ["admin off"]
    site = []
    if internal_ca:
        # A certificate from Caddy's own CA: for testing and private networks, never a prompt.
        options.append("skip_install_trust")
        site.append("tls internal")
    site += [
        "encode zstd gzip",
        f"reverse_proxy 127.0.0.1:{upstream_port} {{",
        "\tflush_interval -1",
        "\ttransport http {",
        "\t\tread_timeout 120s",
        "\t\tresponse_header_timeout 120s",
        "\t}",
        "}",
    ]
    return (
        "{\n" + "".join(f"\t{line}\n" for line in options) + "}\n\n"
        f"{domain} {{\n" + "".join(f"\t{line}\n" for line in site) + "}\n"
    )


def _reason(line: str) -> str:
    """The readable part of a Caddy log line (JSON log or its plain final error)."""
    try:
        entry = json.loads(line)
    except ValueError:
        return line.removeprefix("Error: ").strip()
    if not isinstance(entry, dict):
        return line.strip()
    return str(entry.get("error") or entry.get("msg") or line).strip()


class CaddyProcess:
    """Caddy as a child of NotesMCP, with its certificates and log in ``data_dir``."""

    def __init__(
        self,
        binary: Path,
        *,
        domain: str,
        upstream_port: int,
        data_dir: Path,
        internal_ca: bool,
    ) -> None:
        self._binary = binary
        self._domain = domain
        self._upstream_port = upstream_port
        self._data = data_dir
        self._internal_ca = internal_ca
        self._proc: subprocess.Popen[bytes] | None = None
        self._log: IO[bytes] | None = None
        self._stopping = False

    @property
    def log_path(self) -> Path:
        return self._data / CADDY_LOG

    def start(self) -> None:
        self._data.mkdir(parents=True, exist_ok=True)
        config = self._data / CADDYFILE
        config.write_text(
            caddyfile(self._domain, self._upstream_port, internal_ca=self._internal_ca),
            encoding="utf-8",
        )
        env = {
            **os.environ,
            # Caddy keeps certificates under XDG_DATA_HOME on every platform.
            "XDG_DATA_HOME": str(self._data / "data"),
            "XDG_CONFIG_HOME": str(self._data / "config"),
        }
        self._log = self.log_path.open("wb")
        self._stopping = False
        self._proc = subprocess.Popen(
            [str(self._binary), "run", "--config", str(config), "--adapter", "caddyfile"],
            stdin=subprocess.DEVNULL,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        logger.info("caddy_started", extra={"domain": self._domain, "pid": self._proc.pid})

    def problem(self) -> str | None:
        """Why HTTPS is not running (Caddy exited), or None while it runs."""
        if self._proc is None or self._stopping or self._proc.poll() is None:
            return None
        lines = [
            line
            for line in self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        why = _reason(lines[-1]) if lines else f"Caddy exited with {self._proc.returncode}"
        return f"HTTPS for {self._domain} is not running: {why}"

    def stop(self) -> None:
        self._stopping = True
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=_STOP_WAIT_SECS)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        if self._log is not None:
            with contextlib.suppress(OSError):
                self._log.close()


__all__ = [
    "CADDYFILE",
    "CADDY_LOG",
    "CADDY_VERSION",
    "CaddyProcess",
    "archive_name",
    "caddy_dir",
    "caddyfile",
    "ensure_caddy",
    "install_caddy",
]
