"""Every third-party module the server imports must be a declared runtime dependency.

The dev extra hides gaps: a clean install (or the Docker image, which syncs without dev extras)
failed on ``import httpx`` while the test environment worked.
"""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POSTGRES_ADAPTER = ROOT / "src" / "notesmcp" / "adapters" / "postgres"
POSTGRES_DRIVER = ROOT / "src" / "notesmcp" / "storage" / "postgres"
# Read only by PyInstaller when someone freezes the app; PyInstaller is not a dependency.
PYINSTALLER_HOOKS = ROOT / "src" / "notesmcp" / "_pyinstaller"
# The packaged desktop app; its window, tray and updater come from the "desktop" extra.
DESKTOP = ROOT / "src" / "notesmcp" / "desktop"
DESKTOP_EXTRA = {
    "pystray": "pystray",
    "velopack": "velopack",
    "webview": "pywebview",
}

# import name -> distribution that provides it
DISTRIBUTION = {
    "PIL": "pillow",
    "aiosqlite": "aiosqlite",
    "cryptography": "cryptography",
    "dateparser": "dateparser",
    "psutil": "psutil",
    "httpx": "httpx",
    "jinja2": "jinja2",
    "markdown_it": "markdown-it-py",
    "mdit_py_plugins": "mdit-py-plugins",
    "platformdirs": "platformdirs",
    "prometheus_client": "veloceframework",  # via the [metrics] extra
    "segno": "segno",
    "tomlkit": "tomlkit",
    "pydantic": "pydantic",
    "pydantic_settings": "pydantic-settings",
    "pygments": "pygments",
    "pypdf": "pypdf",
    "tzlocal": "tzlocal",
    "uvicorn": "uvicorn",
    "veloce": "veloceframework",
    "websockets": "websockets",
}


def _imported_top_levels(root: Path = ROOT / "src" / "notesmcp") -> set[str]:
    found: set[str] = set()
    for path in root.rglob("*.py"):
        if POSTGRES_ADAPTER in path.parents or POSTGRES_DRIVER in path.parents:
            continue  # its driver is the optional "postgres" extra
        if PYINSTALLER_HOOKS in path.parents:
            continue
        if DESKTOP in path.parents and root != DESKTOP:
            continue  # checked against the "desktop" extra below
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])
    return {m for m in found if m not in sys.stdlib_module_names and m != "notesmcp"}


def _declared() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names = set()
    for requirement in data["project"]["dependencies"]:
        name = requirement
        for sep in ("[", "=", ">", "<", "~", " "):
            name = name.split(sep, 1)[0]
        names.add(name.lower().replace("_", "-"))
    return names


def test_every_imported_package_is_a_declared_runtime_dependency() -> None:
    declared = _declared()
    unmapped = sorted(m for m in _imported_top_levels() if m not in DISTRIBUTION)
    assert not unmapped, f"add these imports to DISTRIBUTION (and pyproject): {unmapped}"
    missing = sorted(
        f"{module} ({DISTRIBUTION[module]})"
        for module in _imported_top_levels()
        if DISTRIBUTION[module] not in declared
    )
    assert not missing, f"imported but not in [project.dependencies]: {missing}"


def test_the_desktop_app_imports_only_runtime_and_desktop_dependencies() -> None:
    extra = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "optional-dependencies"
    ]["desktop"]
    offered = {r.split(">", 1)[0].split("=", 1)[0].lower() for r in extra}
    declared = _declared()
    wrong = sorted(
        module
        for module in _imported_top_levels(DESKTOP)
        if DESKTOP_EXTRA.get(module) not in offered and DISTRIBUTION.get(module) not in declared
    )
    assert not wrong, f"desktop imports neither a dependency nor the desktop extra: {wrong}"


def _module_names(node: ast.Import | ast.ImportFrom) -> list[str]:
    return [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]


def test_psycopg_is_imported_only_by_the_postgres_packages() -> None:
    importers = sorted(
        str(path.relative_to(ROOT / "src"))
        for path in (ROOT / "src" / "notesmcp").rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Import | ast.ImportFrom)
        and any(name.startswith("psycopg") for name in _module_names(node))
    )
    # Nothing else may import it: without the "postgres" extra the server must still start.
    allowed = (POSTGRES_ADAPTER, POSTGRES_DRIVER)
    assert importers, "no module imports psycopg"
    stray = [p for p in importers if not any((ROOT / "src" / p).is_relative_to(a) for a in allowed)]
    assert not stray, stray
