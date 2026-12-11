"""Each provider folder stays light to discover and keeps to itself (audit target layers)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "sources"
SPEC_MAY_IMPORT = ("notesmcp.registry", "notesmcp.credentials.schema", "notesmcp.core.errors")


def _folders() -> list[Path]:
    return sorted(p for p in SOURCES.iterdir() if (p / "__init__.py").is_file())


def _module_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_there_are_provider_folders() -> None:
    assert [p.name for p in _folders()]


def test_a_provider_folder_package_is_empty() -> None:
    # Discovery imports <folder>.spec, which runs the folder's __init__ first.
    filled = [p.name for p in _folders() if (p / "__init__.py").read_text(encoding="utf-8").strip()]
    assert filled == []


def test_a_spec_imports_nothing_heavier_than_the_registry() -> None:
    heavy = {
        f"{p.name}/spec.py: {module}"
        for p in _folders()
        if (p / "spec.py").is_file()
        for module in _module_imports(p / "spec.py")
        if module.split(".", 1)[0] not in sys.stdlib_module_names
        and not module.startswith(SPEC_MAY_IMPORT)
    }
    assert heavy == set()


def test_a_provider_imports_no_other_provider_folder() -> None:
    names = {p.name for p in _folders()}
    crossing = {
        f"{p.name}/{f.name}: {module}"
        for p in _folders()
        for f in p.glob("*.py")
        for module in _module_imports(f)
        if module.startswith("notesmcp.sources.")
        and module.split(".")[2] in names
        and module.split(".")[2] != p.name
    }
    assert crossing == set()


def test_the_blob_stores_are_file_feeds_and_declare_no_write() -> None:
    from notesmcp.registry import lookup
    from notesmcp.registry.spec import WRITE_CAPABILITIES, SourceKind

    feeds = {s.name for s in lookup.specs() if s.kind is SourceKind.FILE_FEED}
    assert feeds == {"dropbox", "s3", "gdrive"}
    for spec in lookup.specs():
        if spec.kind is SourceKind.FILE_FEED:
            assert not spec.capabilities & WRITE_CAPABILITIES, spec.name
