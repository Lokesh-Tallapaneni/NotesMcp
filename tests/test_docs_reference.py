"""The documentation's generated Reference pages build from the code and carry what they promise.

``documentation/_hooks/reference.py`` builds seven pages and ``reference/openapi.json`` on
every ``mkdocs build``; these tests run
its generators directly, so a code change that breaks a page fails here, in the normal test run,
not only when someone builds the site.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

HOOK = Path(__file__).resolve().parents[1] / "documentation" / "_hooks" / "reference.py"


def _load_hook() -> ModuleType:
    # Registered before it runs, as MkDocs registers a hook: its dataclasses look themselves up.
    spec = importlib.util.spec_from_file_location("notesmcp_docs_reference", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hook() -> Iterator[ModuleType]:
    module = _load_hook()
    yield module
    sys.modules.pop("notesmcp_docs_reference", None)


@pytest.fixture(scope="module")
def pages(hook: ModuleType) -> dict[str, str]:
    generated: dict[str, str] = hook.generate_all()
    return generated


def test_every_nav_page_is_generated(pages: dict[str, str]) -> None:
    assert sorted(pages) == [
        "reference/cli.md",
        "reference/errors.md",
        "reference/mcp-tools.md",
        "reference/rest-api-schema.md",
        "reference/rest-api.md",
        "reference/settings.md",
        "reference/sources.md",
    ]
    for uri, text in pages.items():
        body = _without_front_matter(text)
        assert body.startswith("# "), uri
        assert "Generated from the code" in body, uri
        # The schema page is a short introduction above the rendered document.
        assert len(body) > (500 if uri == "reference/rest-api-schema.md" else 2000), uri


def _without_front_matter(text: str) -> str:
    if not text.startswith("---\n"):
        return text
    return text.split("\n---\n", 1)[1].lstrip("\n")


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("reference/settings.md", "`NOTESMCP_SOURCES`"),
        ("reference/settings.md", "`NOTESMCP_DATABASE_URL`"),
        ("reference/settings.md", "`NOTESMCP_GITHUB_WEBHOOK_SECRET`"),
        ("reference/settings.md", "## Retired settings"),
        ("reference/cli.md", "`--mint-key LABEL`"),
        ("reference/cli.md", "### `notesmcp db`"),
        ("reference/cli.md", "#### `notesmcp agent listen`"),
        ("reference/mcp-tools.md", "### find_items"),
        ("reference/mcp-tools.md", "### create_item"),
        ("reference/mcp-tools.md", "`GET /api/v1/queries/find-items`"),
        ("reference/rest-api.md", "<code>/queries/find-items</code>"),
        ("reference/rest-api.md", "`/api/ui/today/view`"),
        ("reference/rest-api.md", "`/healthz`"),
        ("reference/sources.md", "`NOTESMCP_TODOIST_TOKEN`"),
        ("reference/sources.md", "`/webhooks/github`"),
        ("reference/errors.md", "`not_found`"),
        ("reference/errors.md", "`stale_write`"),
        ("reference/errors.md", "`invalid_api_key`"),
    ],
)
def test_page_names_what_the_code_has(pages: dict[str, str], uri: str, expected: str) -> None:
    assert expected in pages[uri]


def test_a_secret_default_is_never_shown(pages: dict[str, str]) -> None:
    row = next(
        line for line in pages["reference/settings.md"].splitlines() if "NOTESMCP_API_KEY`" in line
    )
    assert "| unset |" in row


_CODE = re.compile(r"(`+).+?\1")


def _cells(row: str) -> int:
    """Table cells in ``row``: pipes outside code spans and not escaped."""
    bare = _CODE.sub("", row.replace("\\|", ""))
    return bare.count("|") - 1


@pytest.mark.parametrize(
    "uri",
    [
        "reference/settings.md",
        "reference/cli.md",
        "reference/mcp-tools.md",
        "reference/rest-api.md",
        "reference/sources.md",
        "reference/errors.md",
    ],
)
def test_every_table_row_has_its_header_cell_count(pages: dict[str, str], uri: str) -> None:
    width = None
    for line in pages[uri].splitlines():
        if not line.startswith("|"):
            width = None
            continue
        if width is None:
            width = _cells(line)
            continue
        assert _cells(line) == width, f"{uri}: {line[:120]}"


def test_generation_leaves_the_process_as_it_found_it(hook: ModuleType) -> None:
    env, cwd = dict(os.environ), Path.cwd()
    hook.settings_page()
    assert dict(os.environ) == env
    assert Path.cwd() == cwd


def test_output_is_deterministic(hook: ModuleType, pages: dict[str, str]) -> None:
    assert hook.settings_page() == pages["reference/settings.md"]
    assert hook.errors_page() == pages["reference/errors.md"]


def test_markdown_escaping(hook: ModuleType) -> None:
    assert hook.md_cell("a | b\nc <d> *e* `x|y`") == "a \\| b c &lt;d&gt; \\*e\\* `x|y`"
    assert hook.md_text("a | b") == "a | b"


def test_the_site_builds_strict_with_the_generated_pages(
    pages: dict[str, str], tmp_path: Path
) -> None:
    """The whole site builds as CI and a deploy would (strict: a broken link or bad page fails),
    and every generated reference page lands in it."""
    pytest.importorskip("mkdocs")
    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    root = HOOK.parents[2]
    config = load_config(config_file=str(root / "mkdocs.yml"), site_dir=str(tmp_path / "site"))
    build(config)
    for uri in pages:
        page = tmp_path / "site" / uri.removesuffix(".md") / "index.html"
        assert page.is_file(), uri
    assert "find_items" in (tmp_path / "site/reference/mcp-tools/index.html").read_text("utf-8")
    published = json.loads((tmp_path / "site" / hook_module().SCHEMA_FILE).read_text("utf-8"))
    assert "/api/v1/queries/find-items" in published["paths"]
    schema_page = (tmp_path / "site/reference/rest-api-schema/index.html").read_text("utf-8")
    assert '<meta http-equiv="Content-Security-Policy"' in schema_page
    for src in re.findall(r'<script[^>]+src="([^"]+)"', schema_page):
        assert not re.match(r"(https?:)?//", src), src
    for src in re.findall(r'<script[^>]+src="(\.\./\.\./assets/[^"]+)"', schema_page):
        assert (tmp_path / "site" / src.removeprefix("../../")).is_file(), src


def test_a_published_page_loads_nothing_from_other_sites(tmp_path: Path) -> None:
    """The repository link must not bring back the theme's GitHub API call on every page."""
    pytest.importorskip("mkdocs")
    from mkdocs.commands.build import build
    from mkdocs.config import load_config

    root = HOOK.parents[2]
    config = load_config(config_file=str(root / "mkdocs.yml"), site_dir=str(tmp_path / "site"))
    build(config)
    home = (tmp_path / "site/index.html").read_text("utf-8")
    assert f'href="{config.repo_url}"' in home
    assert 'data-md-component="source"' not in home
    assert not re.findall(r'<script[^>]+src="(?:https?:)?//[^"]+"', home)
    assert not re.findall(r'<link[^>]+rel="stylesheet"[^>]+href="(?:https?:)?//[^"]+"', home)


def test_generating_a_page_leaves_the_callers_provider_registry_in_place(
    hook: ModuleType,
) -> None:
    """The registry is process-wide: a docs build inside another process (a test run, a plugin
    host) must get back the registry it had, plugins included, even when a page fails."""
    from types import MappingProxyType

    from notesmcp.registry import lookup

    saved = lookup._SPECS
    marker = MappingProxyType({})
    lookup._SPECS = marker
    try:
        hook.settings_page()
        assert lookup._SPECS is marker
        with pytest.raises(RuntimeError), hook.clean_environment():
            raise RuntimeError("a page failed")
        assert lookup._SPECS is marker
    finally:
        lookup._SPECS = saved


def test_a_failure_while_setting_up_leaves_the_callers_process_as_it_was(
    hook: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that fails while the environment is being set up (here an import, which runs after
    the NOTESMCP_* variables are cleared and the folder is changed) still gives back the caller's
    variables, working folder and registry."""
    from types import MappingProxyType

    from notesmcp.registry import lookup

    monkeypatch.setenv("NOTESMCP_DOCS_PROBE", "kept")
    before_cwd = Path.cwd()
    marker = MappingProxyType({})
    monkeypatch.setattr(lookup, "_SPECS", marker)
    monkeypatch.setitem(sys.modules, "notesmcp.config", None)  # the import now fails
    with pytest.raises(ImportError), hook.clean_environment():
        pass
    assert os.environ.get("NOTESMCP_DOCS_PROBE") == "kept"
    assert Path.cwd() == before_cwd
    assert lookup._SPECS is marker


def hook_module() -> ModuleType:
    """The hook as MkDocs loaded it (the ``hook`` fixture's module)."""
    return sys.modules["notesmcp_docs_reference"]


def _refs(node: object) -> list[str]:
    if isinstance(node, dict):
        return [
            ref
            for key, value in node.items()
            for ref in ([value] if key == "$ref" else _refs(value))
        ]
    if isinstance(node, list):
        return [ref for value in node for ref in _refs(value)]
    return []


@pytest.fixture(scope="module")
def schema(hook: ModuleType) -> dict[str, object]:
    published: dict[str, object] = json.loads(hook.public_openapi_text())
    return published


def test_the_schema_publishes_every_api_route_and_nothing_else(
    hook: ModuleType, schema: dict[str, object]
) -> None:
    """Every /api/v1 operation of the real app is in openapi.json; page read models are not."""
    full = hook.app_snapshot().openapi["paths"]
    expected = {
        (path, method)
        for path, item in full.items()
        if path.startswith("/api/v1/")
        for method in item
    }
    paths = schema["paths"]
    assert isinstance(paths, dict)
    published = {(path, method) for path, item in paths.items() for method in item}
    assert published == expected
    assert not any(path.startswith("/api/ui/") for path in paths)


def test_every_schema_reference_resolves_and_every_model_is_used(
    schema: dict[str, object],
) -> None:
    components = schema["components"]
    assert isinstance(components, dict)
    models = components["schemas"]
    names = {ref.removeprefix("#/components/schemas/") for ref in _refs(schema)}
    assert names <= set(models), names - set(models)
    assert set(models) <= names, set(models) - names


def test_the_schema_names_how_to_send_a_key(schema: dict[str, object]) -> None:
    components = schema["components"]
    assert isinstance(components, dict)
    schemes = components["securitySchemes"]
    assert schemes["bearer"] == {**schemes["bearer"], "type": "http", "scheme": "bearer"}
    assert schemes["apiKeyHeader"]["name"] == "X-NotesMCP-API-Key"


def test_every_rest_table_path_links_to_its_operation_in_the_schema(
    hook: ModuleType, pages: dict[str, str], schema: dict[str, object]
) -> None:
    paths = schema["paths"]
    assert isinstance(paths, dict)
    anchors = {
        hook.schema_operation_anchor(op["tags"][0], op["operationId"])
        for item in paths.values()
        for op in item.values()
    }
    linked = re.findall(r'href="\.\./rest-api-schema/#([^"]+)"', pages["reference/rest-api.md"])
    assert linked
    assert set(linked) == anchors


def test_the_schema_page_keeps_other_sites_out(hook: ModuleType, pages: dict[str, str]) -> None:
    """Redoc and the document come from this site; the page policy blocks anything else."""
    text = pages["reference/rest-api-schema.md"]
    policy = hook.SCHEMA_PAGE_POLICY
    assert f'csp: "{policy}"' in text
    for directive in ("default-src 'self'", "img-src 'self' data:", "connect-src 'self'"):
        assert directive in policy
    assert "http" not in policy
    vendored = HOOK.parents[1] / "assets" / "vendor" / hook._REDOC_SCRIPT
    assert vendored.is_file()
    assert (HOOK.parents[1] / "assets" / "vendor" / "LICENSE-redoc.txt").is_file()
    # The bundle's first line points to the notices of the libraries inside it.
    notices = vendored.with_name("redoc.standalone.js.LICENSE.txt")
    assert notices.name in vendored.read_text("utf-8")[:120] and "React" in notices.read_text(
        "utf-8"
    )
    assert f"../../assets/vendor/{hook._REDOC_SCRIPT}" in text


def test_the_schema_names_a_server_so_a_key_never_goes_to_the_docs_host(
    schema: dict[str, object], pages: dict[str, str]
) -> None:
    from notesmcp.config import Settings

    port = Settings.model_fields["web_port"].default
    servers = schema["servers"]
    assert isinstance(servers, list)
    assert [s["url"] for s in servers] == [f"http://127.0.0.1:{port}"]
    assert servers[0]["url"] in pages["reference/rest-api-schema.md"]


def test_the_schema_file_is_deterministic(hook: ModuleType, schema: dict[str, object]) -> None:
    assert json.loads(hook.public_openapi_text()) == schema
