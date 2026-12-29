"""Uninstall from Settings deletes NotesMCP's own files and never a folder's other files."""

from __future__ import annotations

import shutil
import sqlite3
import sys
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from notesmcp.config import Settings
from notesmcp.desktop import uninstall
from notesmcp.desktop.uninstall import cleaned_folders, delete_data
from notesmcp.storage.agent_ids import claim_folder, database_mark, read_claim
from notesmcp.storage.url import parse_database_url

_ATTACHMENT = "01KCZ5Q3W8N2V6R4T9Y7B1M0DX"
_AGENT = "01KCZ5Q3W8N2V6R4T9Y7B1M0AG"


_OTHER = "01KCZ5Q3W8N2V6R4T9Y7B1M0ZZ"


def _database(path: Path, agents: Iterable[str]) -> None:
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE managed_agents (id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO managed_agents VALUES (?)", [(a,) for a in agents])
        db.commit()


def _tree(data: Path, agent: str) -> Path:
    return data / "agents" / agent / f"direct_{agent}" / "opencode"


@pytest.fixture
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    data, config = tmp_path / "data", tmp_path / "config"
    for name in (
        "notes.db",
        "notes.db-wal",
        "notes.db-shm",
        "notes.db.pre-migrate-v40-20261201.bak",
        "runtime.json",
        "notesmcp.lock",
        f"attachments/{_ATTACHMENT}",
        "logs/notesmcp.log",
        "logs/notesmcp.log.1",
        "caddy/Caddyfile",
        "caddy/caddy.log",
        "caddy/data/caddy/certificates/notes.example.com.key",
        "caddy/config/caddy/autosave.json",
        f"agents/{_AGENT}/claude-mcp.json",
        f"agents/{_AGENT}/direct_{_AGENT}/claude-mcp.json",
        f"agents/{_AGENT}/direct_{_AGENT}/codex-ws-token",
        f"agents/{_AGENT}/direct_{_AGENT}/opencode/data/opencode/opencode.db",
    ):
        (data / name).parent.mkdir(parents=True, exist_ok=True)
        (data / name).write_text("x", encoding="utf-8")
    _database(data / "notes.db", [_AGENT])
    config.mkdir()
    (config / "config.toml").write_text("web_port = 8765\n", encoding="utf-8")
    (config / "master.key").write_text("key", encoding="utf-8")
    # The installation here is a SQLite one, whichever database the suite runs on.
    monkeypatch.delenv("NOTESMCP_DATABASE_URL", raising=False)
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(data / "notes.db"))
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(config))
    return data, config


def test_everything_notesmcp_made_is_deleted_with_its_folders(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, config = folders
    delete_data(Settings())
    assert not data.exists() and not config.exists()


def test_another_installations_agents_in_the_same_folder_stay(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, _ = folders
    _database(data / "work.db", [_OTHER])
    theirs = [
        _tree(data, _OTHER) / "data" / "opencode" / "opencode.db",
        data / "agents" / "another-tool" / "project" / "opencode" / "data" / "opencode" / "a.db",
    ]
    for path in theirs:
        path.parent.mkdir(parents=True)
        path.write_text("theirs", encoding="utf-8")
    assert delete_data(Settings()) == []
    assert all(path.read_text(encoding="utf-8") == "theirs" for path in theirs)
    assert not _tree(data, _AGENT).exists()


@pytest.mark.parametrize("database", ["missing", "damaged"])
def test_without_a_readable_database_agent_folders_are_left_and_reported(
    folders: tuple[Path, Path], config_toml: None, database: str
) -> None:
    data, _ = folders
    (data / "notes.db").unlink()
    if database == "damaged":
        (data / "notes.db").write_text("not a database at all", encoding="utf-8")
    assert delete_data(Settings()) == [_tree(data, _AGENT)]
    assert (_tree(data, _AGENT) / "data" / "opencode" / "opencode.db").exists()
    assert not (data / "notes.db").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="making a link needs a privilege on Windows")
@pytest.mark.parametrize("linked", ["agents", "agent", "chat"])
def test_nothing_behind_a_linked_folder_is_deleted(
    folders: tuple[Path, Path], config_toml: None, tmp_path: Path, linked: str
) -> None:
    data, _ = folders
    outside = tmp_path / "outside"
    elsewhere = outside if linked == "chat" else outside / "chat"
    (elsewhere / "opencode").mkdir(parents=True)
    (elsewhere / "opencode" / "mine.txt").write_text("keep", encoding="utf-8")
    (elsewhere / "claude-mcp.json").write_text("keep", encoding="utf-8")
    (outside / "empty").mkdir()
    link = data / "agents" / (_AGENT if linked == "chat" else _OTHER)
    if linked == "chat":
        link = link / "redirect"
    elif linked == "agents":
        # The whole folder moved away; the agent's name in it proves nothing about it.
        shutil.rmtree(data / "agents")
        (outside / _AGENT).mkdir()
        (outside / "chat").rename(outside / _AGENT / "chat")
        elsewhere, link = outside / _AGENT / "chat", data / "agents"
    else:
        _database(data / "notes.db", [_AGENT, _OTHER])
    link.symlink_to(outside, target_is_directory=True)
    within = {"agents": Path(_AGENT, "chat"), "agent": Path("chat"), "chat": Path()}[linked]
    tree = link / within / "opencode"
    assert delete_data(Settings()) == [tree]
    assert (tree / "mine.txt").read_text(encoding="utf-8") == "keep"
    assert (elsewhere / "claude-mcp.json").exists() and (outside / "empty").exists()
    assert link.is_symlink() and not _tree(data, _AGENT).exists()


def test_another_installations_note_deletes_nothing(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    theirs, note = _tree(data, _AGENT), data / "notes.db.uninstall-agents"
    note.write_text(_AGENT, encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_DATABASE_URL", "postgresql://u:p@localhost/notes")
    monkeypatch.setattr(uninstall, "read_agent_ids", lambda url: frozenset({_OTHER}))
    delete_data(Settings())
    assert theirs.exists() and note.read_text(encoding="utf-8") == _AGENT


def test_a_note_says_nothing_about_a_database_put_in_its_place(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, _ = folders
    mine, note = _tree(data, _AGENT), data / "notes.db.uninstall-agents"
    note.write_text(_AGENT, encoding="utf-8")
    (data / "notes.db").write_text("another database, damaged", encoding="utf-8")
    assert delete_data(Settings()) == [mine]
    assert (mine / "data" / "opencode" / "opencode.db").exists()
    assert note.read_text(encoding="utf-8") == _AGENT


def test_what_an_earlier_attempt_left_is_still_reported_under_a_new_database(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, _ = folders
    earlier, note = _tree(data, _OTHER), data / "notes.db.uninstall-agents"
    earlier.mkdir(parents=True)
    note.write_text(_OTHER, encoding="utf-8")
    assert delete_data(Settings()) == [earlier]
    assert earlier.exists() and not _tree(data, _AGENT).exists()
    assert _OTHER in note.read_text(encoding="utf-8")


def test_agents_a_copy_of_the_database_runs_now_stay(
    folders: tuple[Path, Path], config_toml: None, tmp_path: Path
) -> None:
    data, _ = folders
    tree, folder = _tree(data, _AGENT), data / "agents" / _AGENT
    copy = parse_database_url(f"sqlite:///{(tmp_path / 'copy.db').as_posix()}")
    claim_folder(folder, database_mark(copy))
    assert delete_data(Settings()) == [tree]
    assert (tree / "data" / "opencode" / "opencode.db").exists() and read_claim(folder)


def test_agents_this_database_ran_last_go_with_their_mark(
    folders: tuple[Path, Path], config_toml: None
) -> None:
    data, _ = folders
    claim_folder(data / "agents" / _AGENT, database_mark(Settings().database()))
    assert delete_data(Settings()) == []
    assert not data.exists()


def test_a_second_attempt_finishes_a_half_deleted_agent_folder(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    mine, theirs = _tree(data, _AGENT), _tree(data, _OTHER)
    log = mine / "state" / "open.log"
    log.parent.mkdir()
    log.write_text("x", encoding="utf-8")
    theirs.mkdir(parents=True)
    rmtree = shutil.rmtree

    def stuck(path: Path, **kw: Any) -> None:
        if path == mine:
            rmtree(mine / "data")  # what told an OpenCode folder from any other
            raise PermissionError("open.log is in use")
        rmtree(path, **kw)

    with monkeypatch.context() as busy:
        busy.setattr(shutil, "rmtree", stuck)
        assert delete_data(Settings()) == [mine]
    assert log.exists() and not (data / "notes.db").exists()
    assert delete_data(Settings()) == []
    assert not mine.exists() and theirs.exists()
    # Nothing of the uninstall itself stays behind.
    assert [p.name for p in data.iterdir()] == ["agents"]


def test_a_second_attempt_still_knows_a_data_folder_only_the_config_names(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, config = folders
    monkeypatch.delenv("NOTESMCP_SQLITE_PATH")
    toml = config / "config.toml"
    toml.write_text(f"sqlite_path = '{data / 'notes.db'}'\n", encoding="utf-8")
    mine, rmtree = _tree(data, _AGENT), shutil.rmtree

    def stuck(path: Path, **kw: Any) -> None:
        if path == mine:
            raise PermissionError("open.log is in use")
        rmtree(path, **kw)

    with monkeypatch.context() as busy:
        busy.setattr(shutil, "rmtree", stuck)
        assert delete_data(Settings()) == [mine, toml]
    assert not (config / "master.key").exists()
    assert delete_data(Settings()) == []
    assert not data.exists() and not config.exists()


def test_a_note_that_cannot_be_deleted_is_reported(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    note = folders[0] / "notes.db.uninstall-agents"
    unlink = Path.unlink

    def stuck(path: Path, missing_ok: bool = False) -> None:
        if path == note:
            raise PermissionError("in use")
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", stuck)
    assert delete_data(Settings()) == [note]


def test_without_a_note_the_database_stays_to_say_whose_the_rest_is(
    folders: tuple[Path, Path], config_toml: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, _ = folders
    mine, db = _tree(data, _AGENT), data / "notes.db"
    # A folder where the note goes: it cannot be written.
    note = data / "notes.db.uninstall-agents"
    note.mkdir()
    rmtree = shutil.rmtree

    def stuck(path: Path, **kw: Any) -> None:
        if path == mine:
            raise PermissionError("open.log is in use")
        rmtree(path, **kw)

    with monkeypatch.context() as busy:
        busy.setattr(shutil, "rmtree", stuck)
        left = delete_data(Settings())
    assert mine in left and db in left and db.exists()
    assert not (data / "runtime.json").exists()
    note.rmdir()
    assert delete_data(Settings()) == []
    assert not data.exists()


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
    stuck = data / "runtime.json"
    real_unlink = Path.unlink

    def unlink(self: Path, missing_ok: bool = False) -> None:
        if self == stuck:
            raise PermissionError("in use by another process")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", unlink)
    left = delete_data(Settings())
    assert left == [stuck]
    assert sorted(p.name for p in data.iterdir()) == ["runtime.json"]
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


@pytest.mark.parametrize("folder", ["logs", "caddy", "agents", "attachments"])
def test_the_persons_own_files_in_a_notesmcp_named_folder_stay(
    folders: tuple[Path, Path], config_toml: None, folder: str
) -> None:
    # A custom NOTESMCP_SQLITE_PATH such as ~/notes.db puts these folder names in the home folder.
    data, _config = folders
    mine = data / folder / "my-own-file.txt"
    mine.write_text("mine", encoding="utf-8")
    assert delete_data(Settings()) == []
    assert mine.read_text(encoding="utf-8") == "mine"
    assert [p.name for p in (data / folder).iterdir()] == ["my-own-file.txt"]


def test_a_custom_attachments_folder_keeps_its_other_files(
    folders: tuple[Path, Path], config_toml: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    documents = tmp_path / "Documents"
    (documents / "taxes").mkdir(parents=True)
    (documents / "taxes" / "2026.pdf").write_text("mine", encoding="utf-8")
    (documents / "README.txt").write_text("mine", encoding="utf-8")
    (documents / _ATTACHMENT).write_text("x", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_ATTACHMENTS_PATH", str(documents))
    assert delete_data(Settings()) == []
    assert sorted(p.name for p in documents.iterdir()) == ["README.txt", "taxes"]
    assert (documents / "taxes" / "2026.pdf").exists()


def test_the_folders_cleaned_are_named_for_the_confirm_dialog(
    folders: tuple[Path, Path], config_toml: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, config = folders
    assert cleaned_folders(Settings()) == [data, config]
    monkeypatch.setenv("NOTESMCP_ATTACHMENTS_PATH", str(tmp_path / "Documents"))
    assert cleaned_folders(Settings()) == [data, config, tmp_path / "Documents"]
