"""Starting the desktop app (in the tray) at sign-in."""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.desktop import autostart

COMMAND = ["/opt/NotesMCP/NotesMCP.AppImage", "--background"]


def test_linux_writes_and_removes_an_autostart_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert autostart.autostart_enabled() is False
    autostart.set_autostart(True, command=COMMAND)
    entry = (tmp_path / "autostart" / "notesmcp.desktop").read_text(encoding="utf-8")
    assert "Exec=/opt/NotesMCP/NotesMCP.AppImage --background" in entry
    assert "Name=NotesMCP" in entry and "Type=Application" in entry
    assert autostart.autostart_enabled() is True
    autostart.set_autostart(False, command=COMMAND)
    assert autostart.autostart_enabled() is False
    autostart.set_autostart(False, command=COMMAND)  # turning it off twice is fine


def test_a_path_with_spaces_is_quoted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(autostart.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    autostart.set_autostart(True, command=["/home/USER/My Apps/NotesMCP", "--background"])
    entry = (tmp_path / "autostart" / "notesmcp.desktop").read_text(encoding="utf-8")
    assert 'Exec="/home/USER/My Apps/NotesMCP" --background' in entry


class _FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 2
    KEY_READ = 1
    REG_SZ = 1

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def OpenKey(self, *_: object) -> _FakeWinreg:
        return self

    def __enter__(self) -> _FakeWinreg:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def SetValueEx(self, _key: object, name: str, _r: int, _t: int, value: str) -> None:
        self.values[name] = value

    def DeleteValue(self, _key: object, name: str) -> None:
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]

    def QueryValueEx(self, _key: object, name: str) -> tuple[str, int]:
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1


def test_windows_uses_the_run_key(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeWinreg()
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    monkeypatch.setattr(autostart, "_winreg", lambda: fake)
    autostart.set_autostart(
        True, command=[r"C:\Users\USER\AppData\Local\NotesMCP\NotesMCP.exe", "--background"]
    )
    assert fake.values == {
        "NotesMCP": r'"C:\Users\USER\AppData\Local\NotesMCP\NotesMCP.exe" --background'
    }
    assert autostart.autostart_enabled() is True
    autostart.set_autostart(False, command=[])
    autostart.set_autostart(False, command=[])
    assert fake.values == {} and autostart.autostart_enabled() is False
