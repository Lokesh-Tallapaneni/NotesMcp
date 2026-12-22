"""Secret files are their owner's alone, from the first byte, whatever the old file's mode was."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from notesmcp.core.secure_file import private_dir, write_private

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


@pytest.mark.parametrize("before", [None, 0o644, 0o600])
def test_a_secret_file_is_its_owners_alone(tmp_path: Path, before: int | None) -> None:
    path = tmp_path / "nested" / "token"
    if before is not None:
        path.parent.mkdir()
        path.write_text("old", encoding="utf-8")
        path.chmod(before)
    write_private(path, "new secret")
    assert path.read_text(encoding="utf-8") == "new secret"
    assert _mode(path) == 0o600
    assert not path.with_name("token.tmp").exists()


def test_a_stale_temp_file_from_a_crash_is_replaced(tmp_path: Path) -> None:
    path = tmp_path / "token"
    path.with_name("token.tmp").write_text("left over", encoding="utf-8")
    write_private(path, "secret")
    assert path.read_text(encoding="utf-8") == "secret" and _mode(path) == 0o600


def test_a_private_folder_is_its_owners_alone(tmp_path: Path) -> None:
    folder = tmp_path / "agents" / "a1"
    folder.parent.mkdir()
    folder.mkdir(mode=0o755)
    folder.chmod(0o755)
    assert private_dir(folder) == folder
    assert _mode(folder) == 0o700
