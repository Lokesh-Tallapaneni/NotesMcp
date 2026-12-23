"""deploy/render-start.sh writes the first admin key to a private file, never to the service log."""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "render-start.sh"
TOKEN = "nmcp_firstkey.secretpartthatmustnotbelogged"
SH = shutil.which("sh")

pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX sh")


def _fake_bin(tmp_path: Path) -> Path:
    """A `notesmcp` that mints TOKEN, and a `python` that is this interpreter."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "notesmcp"
    fake.write_text(
        '#!/bin/sh\ncase "$1" in\n  --mint-key) echo "' + TOKEN + '" ;;\n'
        '  --web) echo "server started" ;;\nesac\n',
        encoding="utf-8",
        newline="\n",
    )
    py = bin_dir / "python"
    py.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', newline="\n")
    for f in (fake, py):
        f.chmod(0o755)
    return bin_dir


def _run(tmp_path: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        **{k: v for k, v in os.environ.items() if k != "NOTESMCP_DATABASE_URL"},
        "PATH": str(_fake_bin(tmp_path)) + os.pathsep + os.environ.get("PATH", ""),
        "NOTESMCP_SQLITE_PATH": (tmp_path / "data" / "notes.db").as_posix(),
        **extra,
    }
    return subprocess.run(
        [str(SH), SCRIPT.as_posix()], env=env, capture_output=True, text=True, timeout=60
    )


def test_the_first_key_goes_to_a_private_file_not_the_log(tmp_path: Path) -> None:
    done = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    key_file = tmp_path / "data" / "FIRST_ADMIN_KEY"
    assert key_file.read_text().strip() == TOKEN
    assert TOKEN not in done.stdout and TOKEN not in done.stderr
    assert "FIRST_ADMIN_KEY" in done.stdout and "rm " in done.stdout
    assert "server started" in done.stdout
    if os.name == "posix":
        assert stat.S_IMODE(key_file.stat().st_mode) == 0o600


def test_no_key_is_minted_when_one_exists(tmp_path: Path) -> None:
    db = tmp_path / "data" / "notes.db"
    db.parent.mkdir()
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE api_keys (prefix TEXT, revoked_at TEXT)")
        conn.execute("INSERT INTO api_keys VALUES ('abc', NULL)")
    done = _run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "data" / "FIRST_ADMIN_KEY").exists()
    assert TOKEN not in done.stdout


def test_postgres_starts_the_server_without_minting_a_key(tmp_path: Path) -> None:
    done = _run(tmp_path, NOTESMCP_DATABASE_URL="postgresql://u:p@db.example.com:5432/postgres")
    assert done.returncode == 0, done.stderr
    assert "server started" in done.stdout
    assert not (tmp_path / "data" / "FIRST_ADMIN_KEY").exists()
    assert TOKEN not in done.stdout
