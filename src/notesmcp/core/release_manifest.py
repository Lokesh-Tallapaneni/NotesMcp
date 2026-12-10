"""The signed list of a release's files (``release-manifest-<os>.json``).

Each release lists the SHA-256 of every file it ships and is signed with the NotesMCP release key
(Ed25519). The app refuses an update whose files do not match or whose list another key signed.
A package (``.nupkg``, a zip) is also listed by the digest of its contents, because Velopack
rebuilds the full package from a delta: the same files, zipped again into different bytes.
"""

from __future__ import annotations

import base64
import hashlib
import json
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from notesmcp.core.errors import ReleaseVerificationError

_CHUNK = 1024 * 1024


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def package_digest(path: Path) -> str:
    """SHA-256 over every entry's name and content, independent of how the zip was written."""
    digest = hashlib.sha256()
    with zipfile.ZipFile(path) as package:
        for name in sorted(package.namelist()):
            entry = hashlib.sha256()
            with package.open(name) as handle:
                while chunk := handle.read(_CHUNK):
                    entry.update(chunk)
            digest.update(name.encode() + b"\0" + entry.digest())
    return digest.hexdigest()


def _canonical(manifest: Mapping[str, Any]) -> bytes:
    body = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def build_manifest(files: Mapping[str, Path], *, version: str) -> dict[str, Any]:
    """The unsigned list: the version, each file's SHA-256 and each package's contents digest."""
    ordered = sorted(files.items())
    hashes = {name: file_sha256(path) for name, path in ordered}
    packages = {
        name: package_digest(path)
        for name, path in ordered
        if name.endswith(".nupkg") and zipfile.is_zipfile(path)
    }
    return {"version": version, "files": hashes, "packages": packages}


def new_signing_key() -> bytes:
    """A new release key as PEM (keep it outside the repository)."""
    return Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def public_key_of(private_pem: bytes) -> str:
    """The public half, base64 of the 32 raw bytes, as built into the app."""
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the release key must be an Ed25519 key")
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def sign_manifest(manifest: Mapping[str, Any], private_pem: bytes) -> bytes:
    """The manifest with its ``signature`` (base64 Ed25519 over the canonical JSON)."""
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("the release key must be an Ed25519 key")
    signature = base64.b64encode(key.sign(_canonical(manifest))).decode()
    return json.dumps({**manifest, "signature": signature}, indent=2, sort_keys=True).encode()


def verify_manifest(signed: bytes, public_key: str) -> dict[str, Any]:
    """The manifest, once its signature checks out against ``public_key``."""
    try:
        manifest = json.loads(signed)
        signature = base64.b64decode(manifest["signature"], validate=True)
        files = manifest["files"]
        if not isinstance(files, dict) or not isinstance(manifest["version"], str):
            raise TypeError("files must be an object and version a string")
    except (ValueError, KeyError, TypeError) as exc:
        raise ReleaseVerificationError(f"the release manifest is damaged ({exc})") from exc
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key)).verify(
            signature, _canonical(manifest)
        )
    except (InvalidSignature, ValueError) as exc:
        raise ReleaseVerificationError(
            "the release manifest is not signed by the NotesMCP release key"
        ) from exc
    return dict(manifest)


def verify_file(manifest: Mapping[str, Any], name: str, path: Path) -> None:
    """Refuse ``path`` unless its SHA-256 is the one the manifest lists for ``name``."""
    expected = manifest["files"].get(name)
    if expected is None:
        raise ReleaseVerificationError(f"{name} is not in the release manifest")
    if file_sha256(path) == expected:
        return
    contents = manifest.get("packages", {}).get(name)
    try:
        rebuilt_matches = contents is not None and package_digest(path) == contents
    except (zipfile.BadZipFile, OSError, ValueError):
        rebuilt_matches = False
    if not rebuilt_matches:
        raise ReleaseVerificationError(f"{name} differs from the signed release manifest")


__all__ = [
    "build_manifest",
    "file_sha256",
    "new_signing_key",
    "package_digest",
    "public_key_of",
    "sign_manifest",
    "verify_file",
    "verify_manifest",
]
