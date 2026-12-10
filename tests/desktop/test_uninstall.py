"""Uninstall from Settings deletes NotesMCP's own files and never a folder's other files."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.config import Settings
from notesmcp.desktop.uninstall import delete_data


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    data, config = tmp_path / "data", tmp_path / "config"
    folders = (data, config, data / "attachments" / "ab", data / "logs", data / "caddy" / "data")
    for folder in folders:
        folder.mkdir(parents=True)
    for name in (
        "notes.db",
        "notes.db-wal",
        "notes.db-shm",
        "notes.db.pre-migrate-v40-20261201.bak",
        "runtime.json",
        "notesmcp.lock",
        "attachments/ab/file.pdf",
        "logs/notesmcp.log",
        "caddy/data/notes.example.com.key",
    ):
        (data / name).write_text("x", encoding="utf-8")
    (config / "config.toml").write_text("web_port = 8765\n", encoding="utf-8")
    (config / "master.key").write_text("key", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(data / "notes.db"))
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(config))
    return data, config


def test_everything_notesmcp_made_is_deleted_with_its_folders(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, config = folders
    delete_data(Settings())
    assert not data.exists() and not config.exists()


def test_other_files_in_the_same_folders_stay(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, config = folders
    (data / "my-thesis.docx").write_text("mine", encoding="utf-8")
    (config / "other-app.ini").write_text("theirs", encoding="utf-8")
    delete_data(Settings())
    assert sorted(p.name for p in data.iterdir()) == ["my-thesis.docx"]
    assert sorted(p.name for p in config.iterdir()) == ["other-app.ini"]


def test_a_file_that_cannot_be_deleted_does_not_stop_the_rest(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, config = folders
    stuck = data / "notes.db-wal"
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == stuck:
            raise PermissionError("in use by another process")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    left = delete_data(Settings())
    assert left == [stuck]
    assert sorted(p.name for p in data.iterdir()) == ["notes.db-wal"]
    assert not config.exists()


def test_the_open_log_file_is_let_go_before_it_is_deleted(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import logging
    import sys

    data, _config = folders
    stream = (data / "logs" / "notesmcp.log").open("a", encoding="utf-8")
    handler = logging.StreamHandler(stream)
    logging.getLogger().addHandler(handler)
    monkeypatch.setattr(sys, "stderr", stream)
    monkeypatch.setattr(sys, "stdout", stream)
    try:
        assert delete_data(Settings()) == []
        assert stream.closed and handler.stream is not stream
        assert not (data / "logs").exists()
    finally:
        logging.getLogger().removeHandler(handler)
