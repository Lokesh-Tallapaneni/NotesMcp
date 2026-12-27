"""Every write route under /api/v1 declares the key scope it needs.

Walks the live OpenAPI description, so a route added later is covered without editing this file.
A route passes only when its decorator declares ``needs_scope`` (a read sent as POST declares
"read"): that check runs before the body is read, MCP tools included, so a key without permission
hears "not allowed", never what the route accepts (D-B5). A ``require_scope`` in the handler runs
too late and may cover one argument only. Anything else must be in ``SCOPED_ELSEWHERE`` with the
place that does the check.
"""

from __future__ import annotations

import ast
import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from veloce import TestClient

import notesmcp.web.api as api_pkg
from notesmcp.web.api import API_PREFIX
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

API_ROOT = Path(api_pkg.__file__).resolve().parent
WRITES = {"post", "put", "patch", "delete"}

_SETTINGS_GATE = "SettingsAuthMiddleware: an admin key or a signed-in settings session"
SCOPED_ELSEWHERE: dict[tuple[str, str], str] = {
    # POST /api/v1/api-keys (mint) declares needs_scope("admin") on the route itself, so it is
    # not exempted here — the admin guarantee sits on the route, not only on the settings gate.
    ("DELETE", "/api/v1/api-keys/{prefix}"): _SETTINGS_GATE,
    # Any key, read-only ones too, may end itself: it can only ever touch the caller's own key.
    ("DELETE", "/api/v1/api-keys/current"): "any key may end itself (revoke_own)",
    ("PATCH", "/api/v1/api-keys/current"): "a phone may name its own key (name_own_phone)",
    ("POST", "/api/v1/api-keys/ai"): _SETTINGS_GATE,
    ("POST", "/api/v1/api-keys/phone"): _SETTINGS_GATE,
    ("POST", "/api/v1/settings/master-key"): _SETTINGS_GATE,
    ("PUT", "/api/v1/settings/sign-in-codes"): _SETTINGS_GATE,
    ("DELETE", "/api/v1/settings/sign-in-codes"): _SETTINGS_GATE,
    ("POST", "/api/v1/settings/sign-in-codes"): _SETTINGS_GATE,
    ("PUT", "/api/v1/settings/security"): _SETTINGS_GATE,
    ("DELETE", "/api/v1/settings/sessions"): _SETTINGS_GATE,
    ("PUT", "/api/v1/settings/sign-in-password"): _SETTINGS_GATE,
}


@dataclass(frozen=True, slots=True)
class Handler:
    module: str
    declares_scope: bool
    checks_first_in_body: bool
    is_mcp_tool: bool


def _router_prefixes(tree: ast.Module) -> dict[str, str]:
    prefixes: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "id", "") == "APIRouter"
        ):
            prefix = next(
                (ast.literal_eval(k.value) for k in node.value.keywords if k.arg == "prefix"), ""
            )
            for target in node.targets:
                if isinstance(target, ast.Name):
                    prefixes[target.id] = prefix
    return prefixes


def _handlers(root: Path) -> dict[tuple[str, str], Handler]:
    """Write routes declared with a literal path, keyed by (METHOD, full path)."""
    found: dict[tuple[str, str], Handler] = {}
    for f in sorted(root.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        prefixes = _router_prefixes(tree)
        for fn in ast.walk(tree):
            if not isinstance(fn, ast.AsyncFunctionDef | ast.FunctionDef):
                continue
            for deco in fn.decorator_list:
                if not (
                    isinstance(deco, ast.Call)
                    and isinstance(deco.func, ast.Attribute)
                    and deco.func.attr in WRITES
                    and isinstance(deco.func.value, ast.Name)
                    and deco.func.value.id in prefixes
                    and deco.args
                    and isinstance(deco.args[0], ast.Constant)
                ):
                    continue
                keywords = {k.arg: k.value for k in deco.keywords}
                deps = keywords.get("dependencies")
                mcp = keywords.get("expose_as_mcp_tool")
                path = API_PREFIX + prefixes[deco.func.value.id] + str(deco.args[0].value)
                found[(deco.func.attr.upper(), path)] = Handler(
                    module=f.name,
                    declares_scope=deps is not None and "needs_scope" in ast.unparse(deps),
                    checks_first_in_body=any(
                        isinstance(st, ast.Expr)
                        and isinstance(st.value, ast.Call)
                        and getattr(st.value.func, "id", "") == "require_scope"
                        for st in fn.body
                    ),
                    is_mcp_tool=isinstance(mcp, ast.Constant) and mcp.value is True,
                )
    return found


@pytest.fixture(scope="module")
def write_routes() -> Iterator[set[tuple[str, str]]]:
    svc = asyncio.run(_build_aggregator())
    spec = TestClient(create_app(service=svc)).get("/openapi.json").json()
    yield {
        (method.upper(), path)
        for path, ops in spec["paths"].items()
        if path.startswith(API_PREFIX + "/")
        for method in ops
        if method in WRITES
    }
    asyncio.run(svc.cache.close())


def _unchecked(routes: set[tuple[str, str]]) -> list[str]:
    handlers = _handlers(API_ROOT)
    missing = []
    for route in sorted(routes):
        handler = handlers.get(route)
        if route in SCOPED_ELSEWHERE:
            continue
        if handler is None or not handler.declares_scope:
            missing.append(" ".join(route))
    return missing


def test_every_write_route_checks_the_key_scope(write_routes: set[tuple[str, str]]) -> None:
    assert len(write_routes) > 40 and len(_handlers(API_ROOT)) > 30
    assert _unchecked(write_routes) == []


def test_a_check_that_needs_no_input_is_declared_on_the_route() -> None:
    handlers = _handlers(API_ROOT)
    offenders = [" ".join(route) for route, h in handlers.items() if h.checks_first_in_body]
    assert offenders == []


def test_the_exception_list_names_only_live_routes_without_their_own_check(
    write_routes: set[tuple[str, str]],
) -> None:
    handlers = _handlers(API_ROOT)
    stale = [
        " ".join(route)
        for route in SCOPED_ELSEWHERE
        if route not in write_routes or (route in handlers and handlers[route].declares_scope)
    ]
    assert stale == []


def test_the_scan_catches_a_route_without_a_check(tmp_path: Path) -> None:
    (tmp_path / "x.py").write_text(
        'router = APIRouter(prefix="/x")\n\n\n'
        '@router.post("/open")\nasync def open_door():\n    return 1\n\n\n'
        '@router.post("/closed", dependencies=[needs_scope("write")])\nasync def shut():\n'
        "    return 1\n",
        encoding="utf-8",
    )
    found = _handlers(tmp_path)
    assert not found[("POST", "/api/v1/x/open")].declares_scope
    assert found[("POST", "/api/v1/x/closed")].declares_scope
