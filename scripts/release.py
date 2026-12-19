"""Build, pack and sign NotesMCP desktop releases.

    uv run --extra build python scripts/release.py keygen                     # once per maintainer
    uv run --extra build python scripts/release.py build --update-source URL  # dist/NotesMCP/
    uv run --extra build python scripts/release.py pack                       # Releases/<os>/ + manifest

The release key lives outside the repository (``~/.config/notesmcp/release-signing.key``, or the
path in ``NOTESMCP_RELEASE_KEY``); CI writes it from the ``RELEASE_SIGNING_KEY`` secret.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from notesmcp.desktop.caddy import CADDY_VERSION, archive_name  # noqa: E402
from notesmcp.desktop.release_info import INFO_FILE  # noqa: E402
from notesmcp.desktop.updates import PACK_ID, manifest_name  # noqa: E402
from notesmcp.security.release_manifest import (  # noqa: E402
    build_manifest,
    new_signing_key,
    public_key_of,
    sign_manifest,
)

BUILD = ROOT / "build"
DIST = ROOT / "dist"
RELEASES = ROOT / "Releases"
WINDOWS = sys.platform == "win32"


def key_path() -> Path:
    found = os.environ.get("NOTESMCP_RELEASE_KEY")
    return Path(found) if found else Path.home() / ".config" / "notesmcp" / "release-signing.key"


def project_version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def keygen() -> None:
    path = key_path()
    if path.exists():
        raise SystemExit(
            f"{path} exists already; a new key would make older installs refuse updates"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(new_signing_key())
    if not WINDOWS:
        path.chmod(0o600)
    print(f"wrote {path}\npublic key: {public_key_of(path.read_bytes())}")


def write_icons() -> Path:
    """The app icon as .ico (Windows) and .png (Linux AppImage), drawn from the shared mark."""
    from notesmcp.desktop.icon import draw_mark

    folder = BUILD / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    big = draw_mark(256)
    big.save(folder / "notesmcp.png")
    big.save(folder / "notesmcp.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    return folder


def write_release_info(version: str, update_source: str | None) -> None:
    info = {
        "version": version,
        "update_source": update_source,
        "public_key": public_key_of(key_path().read_bytes()),
    }
    INFO_FILE.write_text(json.dumps(info, indent=2), encoding="utf-8")


def build(version: str, update_source: str | None) -> Path:
    write_icons()
    write_release_info(version, update_source)
    out = DIST / "NotesMCP"
    shutil.rmtree(out, ignore_errors=True)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(DIST),
            "--workpath",
            str(BUILD / "pyinstaller"),
            str(ROOT / "packaging" / "notesmcp.spec"),
        ],
        check=True,
    )
    print(f"built {out} ({version})")
    return out


def add_caddy(folder: Path) -> Path:
    """Put the pinned Caddy archive in the release, checked against Caddy's own SHA-512 list.

    The app downloads it from the release (for an own domain) and trusts it only through the
    signed manifest, which lists it like every other file here.
    """
    import httpx

    asset = f"caddy_{CADDY_VERSION}_{'windows_amd64.zip' if WINDOWS else 'linux_amd64.tar.gz'}"
    base = f"https://github.com/caddyserver/caddy/releases/download/v{CADDY_VERSION}"
    cache = BUILD / "caddy" / asset
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        response = httpx.get(f"{base}/{asset}", follow_redirects=True, timeout=120)
        response.raise_for_status()
        cache.write_bytes(response.content)
    sums = httpx.get(
        f"{base}/caddy_{CADDY_VERSION}_checksums.txt", follow_redirects=True, timeout=60
    )
    sums.raise_for_status()
    expected = {
        name: digest
        for digest, name in (line.split() for line in sums.text.splitlines() if line.strip())
    }
    actual = hashlib.sha512(cache.read_bytes()).hexdigest()
    if expected.get(asset) != actual:
        cache.unlink()
        raise SystemExit(f"{asset} does not match Caddy's published SHA-512; not released")
    target = folder / archive_name()
    shutil.copyfile(cache, target)
    print(f"added Caddy {CADDY_VERSION} as {target.name}")
    return target


def sign_folder(folder: Path, version: str) -> Path:
    """Write the signed manifest of every file vpk produced in ``folder``."""
    files = {
        p.name: p
        for p in folder.iterdir()
        if p.is_file() and not p.name.startswith("release-manifest") and p.suffix != ".tmp"
    }
    signed = sign_manifest(build_manifest(files, version=version), key_path().read_bytes())
    target = folder / manifest_name()
    target.write_bytes(signed)
    print(f"signed {len(files)} files into {target}")
    return target


def pack(version: str, channel: str | None) -> Path:
    os_name = "win" if WINDOWS else "linux"
    out = RELEASES / os_name
    out.mkdir(parents=True, exist_ok=True)
    icons = BUILD / "icons"
    command = [
        "vpk",
        "pack",
        "--packId",
        PACK_ID,
        "--packVersion",
        version,
        "--packDir",
        str(DIST / "NotesMCP"),
        "--mainExe",
        "NotesMCP.exe" if WINDOWS else "NotesMCP",
        "--packTitle",
        "NotesMCP",
        "--icon",
        str(icons / ("notesmcp.ico" if WINDOWS else "notesmcp.png")),
        "--outputDir",
        str(out),
    ]
    if channel:
        command += ["--channel", channel]
    subprocess.run(command, check=True)
    add_caddy(out)
    sign_folder(out, version)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(prog="release")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("keygen", help="make the release signing key (once)")
    b = commands.add_parser("build", help="freeze the app into dist/NotesMCP")
    b.add_argument("--version", default=None, help="default: the version in pyproject.toml")
    b.add_argument("--update-source", default=None, help="GitHub repo URL, http feed or folder")
    p = commands.add_parser("pack", help="vpk pack dist/NotesMCP and sign the result")
    p.add_argument("--version", default=None)
    p.add_argument("--channel", default=None)
    s = commands.add_parser("manifest", help="sign the files already in a folder")
    s.add_argument("folder", type=Path)
    s.add_argument("--version", default=None)
    args = parser.parse_args()
    version = getattr(args, "version", None) or project_version()
    if args.command == "keygen":
        keygen()
    elif args.command == "build":
        build(version, args.update_source)
    elif args.command == "pack":
        pack(version, args.channel)
    else:
        sign_folder(args.folder, version)


if __name__ == "__main__":
    main()
