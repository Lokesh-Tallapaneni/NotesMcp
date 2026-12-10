"""Starting the desktop app at sign-in: the Run key on Windows, an XDG autostart entry on Linux."""

from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

_NAME: Final[str] = "NotesMCP"
_RUN_KEY: Final[str] = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _winreg() -> Any:
    import winreg

    return winreg


def _entry_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / "notesmcp.desktop"


def _windows_command(command: Sequence[str]) -> str:
    """The program quoted (a user folder may have spaces), then its arguments."""
    program, *args = command
    return f'"{program}" {subprocess.list2cmdline(args)}'.rstrip()


def _desktop_entry(command: Sequence[str]) -> str:
    exec_line = " ".join(f'"{part}"' if " " in part else shlex.quote(part) for part in command)
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={_NAME}\n"
        "Comment=Start NotesMCP in the tray when you sign in\n"
        f"Exec={exec_line}\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def set_autostart(enabled: bool, *, command: Sequence[str]) -> None:
    """Start ``command`` when this user signs in, or stop doing so."""
    if sys.platform == "win32":
        reg = _winreg()
        with reg.OpenKey(reg.HKEY_CURRENT_USER, _RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
            if enabled:
                reg.SetValueEx(key, _NAME, 0, reg.REG_SZ, _windows_command(command))
            else:
                with contextlib.suppress(FileNotFoundError):
                    reg.DeleteValue(key, _NAME)
        return
    path = _entry_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_desktop_entry(command), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def autostart_enabled() -> bool:
    if sys.platform == "win32":
        reg = _winreg()
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, _RUN_KEY, 0, reg.KEY_READ) as key:
                reg.QueryValueEx(key, _NAME)
        except FileNotFoundError:
            return False
        return True
    return _entry_path().exists()


def launch_command() -> list[str]:
    """How sign-in starts this app: the installed program (the AppImage itself on Linux)."""
    program = os.environ.get("APPIMAGE") or sys.executable
    if getattr(sys, "frozen", False) or os.environ.get("APPIMAGE"):
        return [program, "--background"]
    return [program, "-m", "notesmcp.desktop.app_main", "--background"]


__all__ = ["autostart_enabled", "launch_command", "set_autostart"]
