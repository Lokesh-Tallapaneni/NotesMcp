"""Browsing this computer's folders to pick an agent's working folder."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from notesmcp.config import Settings
from notesmcp.core.errors import ValidationError
from notesmcp.services import agent_folders
from notesmcp.services.agent_folders import list_folders


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(sqlite_path=tmp_path / "server" / "notes.db")


def test_it_lists_folders_only_by_name_without_hidden_ones(
    tmp_path: Path, settings: Settings
) -> None:
    for name in ("beta", "Alpha", ".git", "$Recycle"):
        (tmp_path / name).mkdir()
    (tmp_path / "secret.txt").write_text("x", encoding="utf-8")
    found = list_folders(str(tmp_path), settings)
    assert [f.name for f in found.folders] == ["Alpha", "beta"]
    assert found.folders[0].path == str(tmp_path.resolve() / "Alpha")
    assert found.parent == str(tmp_path.resolve().parent)
    assert found.total == 2


@pytest.mark.skipif(sys.platform == "win32", reason="Windows drops a space at the end of a name")
def test_a_name_that_a_typed_path_would_lose_is_not_offered(
    tmp_path: Path, settings: Settings
) -> None:
    (tmp_path / "app ").mkdir()
    (tmp_path / "app two").mkdir()
    assert [f.name for f in list_folders(str(tmp_path), settings).folders] == ["app two"]


def test_it_starts_at_the_home_folder_which_an_agent_may_not_use(settings: Settings) -> None:
    found = list_folders(None, settings)
    assert found.path == str(Path.home().resolve())
    assert found.places[0].name == "Home"
    assert found.refusal is not None


def test_the_top_of_a_drive_has_no_folder_above(tmp_path: Path, settings: Settings) -> None:
    assert list_folders(tmp_path.anchor, settings).parent is None


def test_it_says_which_folders_an_agent_may_use(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "work").mkdir()
    (tmp_path / "server").mkdir()
    assert list_folders(str(tmp_path / "work"), settings).refusal is None
    assert list_folders(str(tmp_path / "server"), settings).refusal is not None


def test_a_long_list_is_cut_and_says_so(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_folders, "MAX_FOLDERS", 2)
    for name in "abc":
        (tmp_path / name).mkdir()
    found = list_folders(str(tmp_path), settings)
    assert ([f.name for f in found.folders], found.total) == (["a", "b"], 3)


@pytest.mark.parametrize(
    "path", [r"\\host\share", "//host/share", r"\/host\share", "work", "../work", " "]
)
def test_a_network_or_relative_path_is_refused(path: str, settings: Settings) -> None:
    with pytest.raises(ValidationError) as caught:
        list_folders(path, settings)
    assert caught.value.field == "path"


def test_a_missing_folder_or_a_file_is_refused(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    for name in ("nope", "a.txt"):
        with pytest.raises(ValidationError, match="cannot open"):
            list_folders(str(tmp_path / name), settings)


@pytest.mark.parametrize("name", ["loop", "a\0b"])
def test_a_path_that_cannot_be_resolved_is_a_field_error(
    tmp_path: Path, settings: Settings, name: str
) -> None:
    if name == "loop":
        try:
            (tmp_path / name).symlink_to(tmp_path / name)
        except OSError:
            pytest.skip("making a link needs a privilege here")
    with pytest.raises(ValidationError) as caught:
        list_folders(str(tmp_path / name), settings)
    assert caught.value.field == "path"


def test_on_windows_a_link_is_never_followed(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "share" / "inside").mkdir(parents=True)
    (tmp_path / "work").mkdir()
    share = str(tmp_path / "share")
    # Windows alone lets a link point at another host; stand in for one by name.
    looked: list[str] = []

    def leaves(path: str | Path | os.DirEntry[str]) -> bool:
        looked.append(os.fspath(path))
        return looked[-1] == share

    monkeypatch.setattr(agent_folders, "_may_leave_this_computer", leaves)
    assert [f.name for f in list_folders(str(tmp_path), settings).folders] == ["work"]
    for path in (share, str(Path(share) / "inside")):
        with pytest.raises(ValidationError, match="Links"):
            list_folders(path, settings)
    assert str(Path(share) / "inside") not in looked, "looking there would follow the link"


@pytest.mark.skipif(sys.platform == "win32", reason="making a link needs a privilege on Windows")
def test_a_link_to_the_servers_data_is_still_refused(tmp_path: Path, settings: Settings) -> None:
    (tmp_path / "server").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "server")
    found = list_folders(str(tmp_path / "link"), settings)
    assert found.path == str(tmp_path.resolve() / "server")
    assert found.refusal is not None


def test_a_drive_mapped_to_a_share_is_neither_offered_nor_opened(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    looked: list[str] = []

    def exists(path: str) -> bool:
        looked.append(path)
        return path in ("C:\\", "Z:\\")

    monkeypatch.setattr(agent_folders, "_is_network_drive", lambda drive: drive == "Z:")
    monkeypatch.setattr(agent_folders.sys, "platform", "win32")
    monkeypatch.setattr(agent_folders.os.path, "exists", exists)
    assert [p.name for p in agent_folders._places()] == ["Home", "C:"]
    assert "Z:\\" not in looked
    monkeypatch.undo()

    monkeypatch.setattr(agent_folders, "_is_network_drive", lambda drive: True)
    with pytest.raises(ValidationError, match="Network"):
        list_folders(str(tmp_path), settings)
