"""Routes live in web/pages (HTML) or web/api (JSON) and the API prefix is declared once."""

from __future__ import annotations

import ast
import pkgutil
from pathlib import Path

import notesmcp.web.api as api_pkg
from notesmcp.web.api import API_PREFIX, DOMAINS

WEB = Path(api_pkg.__file__).resolve().parent.parent
# Mounted separately from DOMAINS: outside the API prefix or only for aggregator deployments.
SEPARATELY_MOUNTED = {"webhooks", "agents_ws", "settings"}


def _route_paths(path: Path) -> list[str]:
    paths: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        for dec in node.decorator_list:
            is_route = (
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Attribute)
                and isinstance(dec.func.value, ast.Name)
                and dec.func.value.id == "router"
                and dec.args
                and isinstance(dec.args[0], ast.Constant)
                and isinstance(dec.args[0].value, str)
            )
            if is_route:
                paths.append(dec.args[0].value)  # type: ignore[union-attr]
    return paths


def test_no_route_repeats_the_api_prefix() -> None:
    offenders = {
        f.name: [p for p in _route_paths(f) if p.startswith(API_PREFIX)]
        for f in (WEB / "api").rglob("*.py")
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_pages_declare_no_api_routes() -> None:
    offenders = {
        f.name: [p for p in _route_paths(f) if p.startswith(API_PREFIX)]
        for f in (WEB / "pages").rglob("*.py")
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_every_api_module_with_routes_is_mounted() -> None:
    mounted = {m.__name__.rsplit(".", 1)[-1] for m in DOMAINS} | SEPARATELY_MOUNTED
    with_routes = {
        m.name
        for m in pkgutil.iter_modules(api_pkg.__path__)
        if _route_paths(WEB / "api" / f"{m.name}.py")
    }
    assert with_routes - mounted == set()


def test_no_module_is_named_after_a_page_version() -> None:
    names = {p.name for p in WEB.rglob("*.py")}
    assert not any(name.startswith("v3") or "_v3" in name for name in names)


def test_the_scanner_catches_a_prefixed_route(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text('@router.get("/api/v1/x")\nasync def x(): ...\n', encoding="utf-8")
    assert _route_paths(bad) == ["/api/v1/x"]
