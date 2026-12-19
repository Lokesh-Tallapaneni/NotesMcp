"""Own domain: Caddy is fetched from our release, trusted only through the signed list, and run."""

from __future__ import annotations

import io
import sys
import tarfile
import time
import zipfile
from pathlib import Path

import pytest

from notesmcp.core.errors import ConfigError, ReleaseVerificationError
from notesmcp.desktop import caddy
from notesmcp.desktop.caddy import CaddyProcess, archive_name, caddyfile, ensure_caddy
from notesmcp.desktop.release_info import ReleaseInfo
from notesmcp.desktop.updates import manifest_name
from notesmcp.security.release_manifest import (
    build_manifest,
    new_signing_key,
    public_key_of,
    sign_manifest,
)

BINARY = b"#!/bin/sh\necho caddy\n"


def test_the_caddyfile_proxies_the_domain_to_the_public_listener() -> None:
    text = caddyfile("notes.example.com", 8766, internal_ca=False)
    assert "notes.example.com {" in text
    assert "reverse_proxy 127.0.0.1:8766" in text
    assert "flush_interval -1" in text, "live updates stream without buffering"
    assert "admin off" in text
    assert "tls internal" not in text


def test_the_internal_ca_is_for_testing_and_private_networks() -> None:
    assert "tls internal" in caddyfile("notes.test", 8766, internal_ca=True)


def test_each_platform_has_its_own_archive() -> None:
    assert archive_name("win32") == "caddy-win.zip"
    assert archive_name("linux") == "caddy-linux.tar.gz"


def _archive(platform: str, body: bytes) -> bytes:
    out = io.BytesIO()
    if platform == "win32":
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("LICENSE", "Apache")
            z.writestr("caddy.exe", body)
    else:
        with tarfile.open(fileobj=out, mode="w:gz") as t:
            for name, data in (("LICENSE", b"Apache"), ("caddy", body)):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
    return out.getvalue()


def _release(tmp_path: Path, *, tamper: bool = False) -> ReleaseInfo:
    key = new_signing_key()
    feed = tmp_path / "feed"
    feed.mkdir()
    name = archive_name()
    (feed / name).write_bytes(_archive(sys.platform, BINARY))
    signed = sign_manifest(build_manifest({name: feed / name}, version="1.3.0"), key)
    (feed / manifest_name()).write_bytes(signed)
    if tamper:
        (feed / name).write_bytes(_archive(sys.platform, b"something else"))
    return ReleaseInfo(version="1.3.0", update_source=str(feed), public_key=public_key_of(key))


def test_a_packaged_app_fetches_caddy_from_its_release_and_checks_it(tmp_path: Path) -> None:
    dest = tmp_path / "caddy"
    found = ensure_caddy(dest, info=_release(tmp_path))
    assert found == dest / ("caddy.exe" if sys.platform == "win32" else "caddy")
    assert found.read_bytes() == BINARY
    assert sorted(p.name for p in dest.iterdir()) == [found.name], "only the program"


def test_a_download_whose_hash_differs_is_refused(tmp_path: Path) -> None:
    dest = tmp_path / "caddy"
    with pytest.raises(ReleaseVerificationError, match="differs from the signed release manifest"):
        ensure_caddy(dest, info=_release(tmp_path, tamper=True))
    assert not dest.exists() or not any(dest.iterdir())


def test_caddy_is_fetched_once(tmp_path: Path) -> None:
    dest = tmp_path / "caddy"
    info = _release(tmp_path)
    first = ensure_caddy(dest, info=info)
    (tmp_path / "feed" / archive_name()).unlink()
    assert ensure_caddy(dest, info=info) == first


def test_from_source_it_uses_a_caddy_you_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(caddy.shutil, "which", lambda name: "/usr/bin/caddy")
    assert ensure_caddy(tmp_path / "caddy", info=None) == Path("/usr/bin/caddy")
    monkeypatch.setattr(caddy.shutil, "which", lambda name: None)
    with pytest.raises(ConfigError, match="needs Caddy"):
        ensure_caddy(tmp_path / "caddy", info=None)


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="fake caddy is a shell script")


def _fake(tmp_path: Path, script: str) -> Path:
    binary = tmp_path / "caddy"
    binary.write_text("#!/bin/sh\n" + script, encoding="utf-8")
    binary.chmod(0o755)
    return binary


@posix_only
def test_caddy_that_stops_says_why(tmp_path: Path) -> None:
    binary = _fake(
        tmp_path,
        'echo "loading config" >&2\n'
        'echo "listen tcp :443: bind: address already in use" >&2\n'
        "exit 1\n",
    )
    proc = CaddyProcess(
        binary,
        domain="notes.example.com",
        upstream_port=8766,
        data_dir=tmp_path / "data",
        internal_ca=False,
    )
    proc.start()
    for _ in range(100):
        if proc.problem():
            break
        time.sleep(0.05)
    assert proc.problem() == (
        "HTTPS for notes.example.com is not running: listen tcp :443: bind: address already in use"
    )
    assert (tmp_path / "data" / "Caddyfile").read_text(encoding="utf-8") == caddyfile(
        "notes.example.com", 8766, internal_ca=False
    )
    proc.stop()


@posix_only
def test_running_caddy_has_no_problem_and_stops(tmp_path: Path) -> None:
    binary = _fake(tmp_path, "exec sleep 30\n")
    proc = CaddyProcess(
        binary,
        domain="notes.example.com",
        upstream_port=8766,
        data_dir=tmp_path / "data",
        internal_ca=False,
    )
    proc.start()
    time.sleep(0.2)
    assert proc.problem() is None
    proc.stop()
    assert proc.problem() is None, "stopping on purpose is not a problem"
