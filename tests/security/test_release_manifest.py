"""The signed list of a release's files: an update is applied only when every file matches it."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from notesmcp.core.errors import ReleaseVerificationError
from notesmcp.security.release_manifest import (
    build_manifest,
    new_signing_key,
    public_key_of,
    sign_manifest,
    verify_file,
    verify_manifest,
)


@pytest.fixture
def release(tmp_path: Path) -> dict[str, Path]:
    files = {
        "NotesMCP-1.2.0-full.nupkg": b"full package",
        "NotesMCP-win-Setup.exe": b"installer",
    }
    out = {}
    for name, body in files.items():
        (tmp_path / name).write_bytes(body)
        out[name] = tmp_path / name
    return out


@pytest.fixture
def key() -> bytes:
    return new_signing_key()


def test_a_signed_manifest_verifies_and_names_every_file(
    release: dict[str, Path], key: bytes
) -> None:
    signed = sign_manifest(build_manifest(release, version="1.2.0"), key)
    manifest = verify_manifest(signed, public_key_of(key))
    assert manifest["version"] == "1.2.0"
    assert set(manifest["files"]) == set(release)
    for name, path in release.items():
        verify_file(manifest, name, path)


def test_a_changed_file_or_foreign_signature_is_refused(
    release: dict[str, Path], key: bytes
) -> None:
    signed = sign_manifest(build_manifest(release, version="1.2.0"), key)
    manifest = verify_manifest(signed, public_key_of(key))
    release["NotesMCP-1.2.0-full.nupkg"].write_bytes(b"full packagE")
    with pytest.raises(ReleaseVerificationError, match=r"NotesMCP-1\.2\.0-full\.nupkg"):
        verify_file(manifest, "NotesMCP-1.2.0-full.nupkg", release["NotesMCP-1.2.0-full.nupkg"])
    other = public_key_of(new_signing_key())
    with pytest.raises(ReleaseVerificationError, match="not signed by the NotesMCP release key"):
        verify_manifest(signed, other)


def test_an_edited_manifest_is_refused(release: dict[str, Path], key: bytes) -> None:
    signed = json.loads(sign_manifest(build_manifest(release, version="1.2.0"), key))
    signed["files"]["NotesMCP-win-Setup.exe"] = "0" * 64
    with pytest.raises(ReleaseVerificationError, match="not signed"):
        verify_manifest(json.dumps(signed).encode(), public_key_of(key))


def test_a_file_the_manifest_does_not_list_is_refused(release: dict[str, Path], key: bytes) -> None:
    manifest = verify_manifest(
        sign_manifest(build_manifest(release, version="1.2.0"), key), public_key_of(key)
    )
    with pytest.raises(ReleaseVerificationError, match="not in the release manifest"):
        verify_file(manifest, "extra.nupkg", release["NotesMCP-win-Setup.exe"])


@pytest.mark.parametrize("body", [b"", b"not json", b'{"files": {}}', b"[]"])
def test_a_damaged_manifest_is_refused(body: bytes, key: bytes) -> None:
    with pytest.raises(ReleaseVerificationError):
        verify_manifest(body, public_key_of(key))


def test_the_signing_key_is_a_pem_ed25519_key(key: bytes) -> None:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    assert isinstance(load_pem_private_key(key, password=None), Ed25519PrivateKey)
    assert len(public_key_of(key)) == 44  # base64 of 32 raw bytes


def _zip(path: Path, entries: dict[str, bytes], *, level: int) -> Path:
    import zipfile

    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=level) as z:
        for name, body in entries.items():
            z.writestr(name, body)
    return path


def test_a_package_rebuilt_from_a_delta_verifies_by_its_contents(
    tmp_path: Path, key: bytes
) -> None:
    """Velopack rebuilds the full package from a delta: same files, different zip bytes."""
    entries = {"lib/app/NotesMCP.exe": b"exe", "lib/app/_internal/base.zip": b"code"}
    name = "NotesMCP-1.3.0-full.nupkg"
    original = _zip(tmp_path / name, entries, level=9)
    manifest = verify_manifest(
        sign_manifest(build_manifest({name: original}, version="1.3.0"), key), public_key_of(key)
    )
    rebuilt = _zip(tmp_path / "rebuilt.nupkg", dict(reversed(entries.items())), level=1)
    assert rebuilt.read_bytes() != original.read_bytes()
    verify_file(manifest, name, rebuilt)

    changed = _zip(
        tmp_path / "changed.nupkg", {**entries, "lib/app/NotesMCP.exe": b"evil"}, level=1
    )
    with pytest.raises(ReleaseVerificationError, match="differs"):
        verify_file(manifest, name, changed)
    extra = _zip(tmp_path / "extra.nupkg", {**entries, "lib/app/extra.dll": b"x"}, level=1)
    with pytest.raises(ReleaseVerificationError, match="differs"):
        verify_file(manifest, name, extra)


def test_a_damaged_package_is_refused_not_crashed(tmp_path: Path, key: bytes) -> None:
    name = "NotesMCP-1.3.0-full.nupkg"
    original = _zip(tmp_path / name, {"a": b"1"}, level=9)
    manifest = verify_manifest(
        sign_manifest(build_manifest({name: original}, version="1.3.0"), key), public_key_of(key)
    )
    broken = tmp_path / "broken.nupkg"
    broken.write_bytes(b"PK\x03\x04 not really a zip")
    with pytest.raises(ReleaseVerificationError, match="differs"):
        verify_file(manifest, name, broken)
