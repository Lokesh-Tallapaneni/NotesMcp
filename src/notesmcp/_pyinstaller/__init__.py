"""PyInstaller hooks: a frozen build must include the modules the app finds by scanning.

Provider folders (``registry.discovery``), the sync hooks (``hooks.discovery``) and the ``web/api``
domains (``web.api``) are found with ``pkgutil`` at run time, which a frozen build's import
analysis cannot see. PyInstaller reads this directory through the ``pyinstaller40`` entry
point in ``pyproject.toml``.
"""

from __future__ import annotations

from pathlib import Path


def get_hook_dirs() -> list[str]:
    return [str(Path(__file__).resolve().parent)]
