"""The documentation's generated Reference pages build from the code and carry what they promise.

``documentation/_hooks/reference.py`` builds six pages on every ``mkdocs build``; these tests run
its generators directly, so a code change that breaks a page fails here, in the normal test run,
not only when someone builds the site.
"""

from __future__ import annotations

import importlib.util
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
        "reference/rest-api.md",
        "reference/settings.md",
        "reference/sources.md",
    ]
    for uri, text in pages.items():
        assert text.startswith("# "), uri
        assert "Generated from the code" in text, uri
        assert len(text) > 2000, uri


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
        ("reference/rest-api.md", "`/queries/find-items`"),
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
