"""Which layer may import which, with relative imports resolved (CLAUDE.md "Architecture")."""

from __future__ import annotations

import ast
from pathlib import Path

import notesmcp

SRC = Path(notesmcp.__file__).resolve().parent

# Imports of another package's private module that exist today; a new one fails the ratchet.
KNOWN_PRIVATE = {
    "adapters/_sqlite_cache.py:notesmcp.cache._protocols",
    "aggregator/overlay_writes.py:notesmcp.cache._priorities",
    "aggregator/registry.py:notesmcp.sources._registry",
    "aggregator/item_writes.py:notesmcp.cache._priorities",
    "bootstrap.py:notesmcp.aggregator._stub",
    "cache/_protocols.py:notesmcp.adapters._sqlite_cache",
    "cache/unified.py:notesmcp.adapters._sqlite_cache",
    "config.py:notesmcp.sources._registry",
    "credentials/trial.py:notesmcp.sources._registry",
    "doctor.py:notesmcp.sources._registry",
    "services/_shared.py:notesmcp.aggregator._row",
    "services/guards.py:notesmcp.sources._registry",
    "services/items.py:notesmcp.sources._remote_attachments",
    "services/priorities.py:notesmcp.cache._priorities",
}


def _imports(path: Path, root: Path) -> list[tuple[int, str]]:
    """Every module (and ``module.name``) ``path`` imports, relative imports made absolute."""
    package = ["notesmcp", *path.relative_to(root).parts[:-1]]
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            found.append((node.lineno, module))
            found += [(node.lineno, f"{module}.{alias.name}") for alias in node.names]
        elif isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
    return found


def _offenders(root: Path, layer: str, denied: list[str]) -> list[str]:
    hits = {
        f"{f.relative_to(root).as_posix()}:{line}:{module}"
        for f in (root / layer).rglob("*.py")
        for line, module in _imports(f, root)
        if any(module == d or module.startswith(d + ".") for d in denied)
    }
    return sorted(hits)


def _private_imports(root: Path) -> set[str]:
    found = set()
    for f in root.rglob("*.py"):
        owner = f.relative_to(root).parts[0]
        for _, module in _imports(f, root):
            parts = module.split(".")
            if (
                len(parts) >= 3
                and parts[0] == "notesmcp"
                and parts[1] != owner
                and parts[2].startswith("_")
                and not parts[2].startswith("__")
            ):
                found.add(f"{f.relative_to(root).as_posix()}:{'.'.join(parts[:3])}")
    return found


SERVICES_DENY = ["notesmcp.web", "veloce", "starlette"]
WEB_DENY = ["notesmcp.cache", "notesmcp.adapters"]
# A hook is given a HookContext; it never reaches the cache, a provider or the web layer.
HOOKS_DENY = [
    f"notesmcp.{p}"
    for p in ("services", "web", "adapters", "aggregator", "sources", "cache", "credentials")
]
# Storage takes who acted as arguments; it never reads request context or a layer above it.
CACHE_DENY = [
    f"notesmcp.{p}"
    for p in ("security", "services", "web", "aggregator", "sources", "hooks", "credentials")
]
CORE_DENY = [
    f"notesmcp.{p}" for p in ("services", "web", "adapters", "aggregator", "sources", "cache")
]


def test_services_import_neither_the_web_layer_nor_the_http_framework() -> None:
    assert _offenders(SRC, "services", SERVICES_DENY) == []


def test_routes_and_pages_import_neither_the_cache_nor_the_adapters() -> None:
    assert _offenders(SRC, "web/api", WEB_DENY) + _offenders(SRC, "web/pages", WEB_DENY) == []


def test_core_imports_no_layer_above_it() -> None:
    assert _offenders(SRC, "core", CORE_DENY) == []


def test_the_cache_imports_neither_request_context_nor_a_layer_above_it() -> None:
    assert _offenders(SRC, "cache", CACHE_DENY) == []


def test_hooks_import_no_layer_they_are_not_given() -> None:
    assert _offenders(SRC, "hooks", HOOKS_DENY) == []


def test_no_new_import_of_another_packages_private_module() -> None:
    assert _private_imports(SRC) - KNOWN_PRIVATE == set()


def test_the_known_private_imports_all_still_exist() -> None:
    # A fixed import leaves the list, so the ratchet only ever shrinks.
    assert KNOWN_PRIVATE - _private_imports(SRC) == set()


def test_the_guards_resolve_relative_imports_and_catch_each_kind(tmp_path: Path) -> None:
    for folder, text in {
        "services/x.py": "from ..web.schemas import ItemResponse\nimport veloce\n",
        "web/api/y.py": "from notesmcp.cache.unified import UnifiedCache\n",
        "core/z.py": "from ..services import items\n",
        "web/w.py": "from notesmcp.cache._records import RecordsMixin\n",
    }.items():
        (tmp_path / folder).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / folder).write_text(text, encoding="utf-8")
    assert [h.rsplit(":", 1)[1] for h in _offenders(tmp_path, "services", SERVICES_DENY)] == [
        "notesmcp.web.schemas",
        "notesmcp.web.schemas.ItemResponse",
        "veloce",
    ]
    assert _offenders(tmp_path, "web/api", WEB_DENY)
    assert _offenders(tmp_path, "core", CORE_DENY)
    assert "web/w.py:notesmcp.cache._records" in _private_imports(tmp_path)
