"""Each runtime folder is light to discover and keeps to itself, like the source folders."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

from notesmcp.agent_sessions import runtime_registry
from notesmcp.core.errors import ConfigError

RUNTIMES = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "agent_sessions" / "runtimes"
PACKAGE = "notesmcp.agent_sessions.runtimes"
SPEC_MAY_IMPORT = ("notesmcp.agent_sessions.runtime",)
# Shared plumbing every runtime may build on.
SHARED = ("notesmcp.agent_sessions.runtime", "notesmcp.agent_sessions.process", f"{PACKAGE}._")


def _folders() -> list[Path]:
    return sorted(p for p in RUNTIMES.iterdir() if (p / "__init__.py").is_file())


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_every_folder_is_a_registered_runtime() -> None:
    assert [p.name for p in _folders()] == sorted(runtime_registry.names())


def test_a_runtime_folder_package_is_empty() -> None:
    filled = [p.name for p in _folders() if (p / "__init__.py").read_text(encoding="utf-8").strip()]
    assert filled == []


def test_a_spec_imports_nothing_heavier_than_the_contract() -> None:
    heavy = {
        f"{p.name}/spec.py: {module}"
        for p in _folders()
        for module in _imports(p / "spec.py")
        if module.split(".", 1)[0] not in sys.stdlib_module_names
        and not module.startswith(SPEC_MAY_IMPORT)
        # load() imports its own runtime module lazily.
        and module != f"{PACKAGE}.{p.name}.runtime"
    }
    assert heavy == set()


def test_a_runtime_imports_only_its_folder_and_shared_plumbing() -> None:
    crossing = {
        f"{p.name}/{f.name}: {module}"
        for p in _folders()
        for f in p.glob("*.py")
        for module in _imports(f)
        if module.startswith("notesmcp.")
        and not module.startswith((f"{PACKAGE}.{p.name}.", *SHARED))
        and not module.startswith("notesmcp.core.")
    }
    assert crossing == set()


def test_specs_are_sorted_and_labelled() -> None:
    specs = runtime_registry.specs()
    assert [s.name for s in specs] == ["claude", "codex", "hermes", "opencode"]
    assert runtime_registry.label("hermes") == "Hermes Agent"
    assert runtime_registry.label("retired") == "retired"
    assert runtime_registry.get("retired") is None


def _package_with(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, spec_source: str) -> str:
    root = tmp_path / "fake_runtimes"
    (root / "alpha").mkdir(parents=True)
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "alpha" / "__init__.py").write_text("", encoding="utf-8")
    (root / "alpha" / "spec.py").write_text(spec_source, encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in [m for m in sys.modules if m.startswith("fake_runtimes")]:
        monkeypatch.delitem(sys.modules, name)
    return "fake_runtimes"


def test_a_spec_must_be_a_runtime_spec(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    package = _package_with(monkeypatch, tmp_path, "SPEC = 'not a spec'\n")
    with pytest.raises(ConfigError, match="must declare SPEC"):
        runtime_registry.discover(package)


def test_a_spec_must_match_its_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = (
        "from notesmcp.agent_sessions.runtime import ProgramSearch, RuntimeSpec\n"
        "SPEC = RuntimeSpec(name='beta', label='B', program_name='b',\n"
        "                   program=ProgramSearch(commands=()), load=lambda: None)\n"
    )
    package = _package_with(monkeypatch, tmp_path, source)
    with pytest.raises(ConfigError, match="not its folder"):
        runtime_registry.discover(package)


def test_discovery_loads_no_runtime_module() -> None:
    # A fresh interpreter: other tests have imported the runtimes already.
    code = (
        "import sys\n"
        "from notesmcp.agent_sessions import runtime_registry\n"
        "assert runtime_registry.discover()\n"
        f"print(sorted(m for m in sys.modules if m.startswith('{PACKAGE}.')))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = ast.literal_eval(out.stdout.strip())
    assert [m for m in loaded if not m.endswith(".spec")] == [
        f"{PACKAGE}.{p.name}" for p in _folders()
    ]
