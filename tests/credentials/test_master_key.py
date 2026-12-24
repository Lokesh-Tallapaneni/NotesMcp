"""Bootstrap resolution + rotation for the master key.

Covers the three-step cascade — env > file > auto-generate — and the
stage-then-commit write-back used by a rotation.
The auto-generate path must produce a per-deploy random key (no shared
default that would be identical across every install).
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.credentials import master_key as mk


def test_env_var_wins_over_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """An explicit env var trumps any on-disk key file."""
    (tmp_path / "master.key").write_text("from-disk\n", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_MASTER_KEY", "from-env")
    resolved = mk.load_or_generate(config_dir=tmp_path)
    assert resolved.value == "from-env"
    assert resolved.source == "env"
    assert resolved.path is None


def test_file_used_when_env_absent(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """With no env var set, the key file gets loaded as the second-priority source."""
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    key_path = tmp_path / "master.key"
    key_path.write_text("from-disk-secret\n", encoding="utf-8")
    resolved = mk.load_or_generate(config_dir=tmp_path)
    assert resolved.value == "from-disk-secret"
    assert resolved.source == "file"
    assert resolved.path == key_path


def test_auto_generates_when_neither_env_nor_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """First boot on a fresh deploy: generate a random key and write it down."""
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    resolved = mk.load_or_generate(config_dir=tmp_path)
    assert resolved.source == "auto"
    assert resolved.value
    assert resolved.path == tmp_path / "master.key"
    assert resolved.path.read_text(encoding="utf-8").strip() == resolved.value


def test_two_fresh_deploys_get_different_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No shared default — two installs MUST NOT produce the same key."""
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    dir_a = tmp_path / "deploy-a"
    dir_b = tmp_path / "deploy-b"
    key_a = mk.load_or_generate(config_dir=dir_a)
    key_b = mk.load_or_generate(config_dir=dir_b)
    assert key_a.value != key_b.value
    assert key_a.source == "auto"
    assert key_b.source == "auto"


def test_generated_key_file_has_0o600_mode(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Generated key file must not be world/group readable on POSIX."""
    if sys.platform == "win32":
        pytest.skip("POSIX mode bits — Windows ACLs differ")
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    resolved = mk.load_or_generate(config_dir=tmp_path)
    assert resolved.path is not None
    mode = stat.S_IMODE(os.stat(resolved.path).st_mode)
    assert mode == 0o600, f"expected 0o600, got 0o{mode:o}"


def test_staged_key_becomes_live_on_commit(tmp_path: Path) -> None:
    """A staged key leaves master.key alone until the commit replaces it."""
    (tmp_path / "master.key").write_text("old-secret\n", encoding="utf-8")
    staged = mk.stage_rotation(new_key="brand-new-secret", config_dir=tmp_path)
    assert staged == tmp_path / "master.key.new"
    assert (tmp_path / "master.key").read_text(encoding="utf-8").strip() == "old-secret"
    path = mk.commit_rotation(config_dir=tmp_path)
    assert path == tmp_path / "master.key"
    assert path.read_text(encoding="utf-8").strip() == "brand-new-secret"
    assert not staged.exists()


def test_stage_rotation_rejects_empty_key(tmp_path: Path) -> None:
    """Refuse to stage an empty value."""
    with pytest.raises(ValidationError):
        mk.stage_rotation(new_key="", config_dir=tmp_path)


def test_default_config_dir_honors_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """NOTESMCP_CONFIG_DIR steers the lookup so tests + custom installs stay isolated."""
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "elsewhere"))
    assert mk.default_config_dir() == tmp_path / "elsewhere"


def test_generate_produces_distinct_high_entropy_secrets() -> None:
    """secrets.token_urlsafe(32) — different each call, urlsafe-b64 length ~43."""
    a, b = mk.generate(), mk.generate()
    assert a != b
    assert 40 <= len(a) <= 48


def test_the_key_never_shows_in_its_repr() -> None:
    """A traceback with locals or an f-string {mk!r} printed it (S7-13)."""
    key = mk.MasterKey(value="s3cret-value", source="env", path=None)
    assert "s3cret-value" not in repr(key) and "env" in repr(key)
