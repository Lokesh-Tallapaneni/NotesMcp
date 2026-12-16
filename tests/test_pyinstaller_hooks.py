"""A frozen build keeps every module the app finds by scanning (audit G3).

PyInstaller is not installed here, so the hooks are checked as data: each scanned package has a
hook collecting its submodules, and the entry point PyInstaller reads names the hook directory.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from notesmcp._pyinstaller import get_hook_dirs

ROOT = Path(__file__).resolve().parents[1]
SCANNED = ("notesmcp.sources", "notesmcp.web.api", "notesmcp.agent_sessions.runtimes")


def test_each_scanned_package_has_a_hook_that_collects_it() -> None:
    (hook_dir,) = get_hook_dirs()
    for package in SCANNED:
        hook = Path(hook_dir) / f"hook-{package}.py"
        assert f'collect_submodules("{package}"' in hook.read_text(encoding="utf-8"), package


def test_pyinstaller_finds_the_hook_directory_through_the_entry_point() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    target = project["entry-points"]["pyinstaller40"]["hook-dirs"]
    assert target == "notesmcp._pyinstaller:get_hook_dirs"
