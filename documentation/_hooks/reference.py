"""MkDocs hook: build the Reference pages from the live code on every build.

Six pages under ``reference/`` are generated, never written by hand: settings, the command line,
MCP tools, the REST API, sources and error codes. Each is read from the objects the server itself
uses (the pydantic ``Settings`` model, the argparse parser, the app's ``tools/list`` answer and
OpenAPI document, the provider registry, the error classes), so the pages cannot drift from the
code.

How the pages reach MkDocs: ``on_files`` adds each one as an in-memory ``File.generated`` at its
``reference/<name>.md`` path, before MkDocs builds the nav, so the nav entries in ``mkdocs.yml``
resolve and ``mkdocs build --strict`` passes. Nothing is written to the docs folder and there is
no committed stub to keep in step; ``.gitignore`` lists the six paths so a page saved there by
hand while previewing is never committed (a file found there is replaced by the generated one).

Generation runs in a clean environment: no ``NOTESMCP_*`` variable of the developer's, no
``.env`` (the working folder is a fresh temporary one), no ``config.toml`` or ``master.key`` (the
config folder is a fresh temporary one), no provider plugins and no network. The app is built on
an in-memory SQLite database with only the local source, as the test suite builds it. Output is
sorted, so two builds of the same code give the same pages. Any failure stops the build with the
error: a page is never published empty.

Run directly to write the pages to a folder for a look without MkDocs:
``uv run python documentation/_hooks/reference.py OUT_DIR``.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import contextlib
import functools
import html
import importlib
import inspect
import json
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import UnionType
from typing import TYPE_CHECKING, Any, Literal, Union, get_args, get_origin

if TYPE_CHECKING:
    from mkdocs.config.defaults import MkDocsConfig
    from mkdocs.structure.files import Files

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PY = REPO_ROOT / "src" / "notesmcp" / "config.py"

_GENERATED_NOTE = (
    '!!! info "Generated from the code"\n'
    "    This page is built from the NotesMCP source code every time the documentation is built, "
    "so it always matches the version it ships with. Do not edit it by hand: change the code "
    "(or `documentation/_hooks/reference.py`) instead.\n"
)


class GenerationError(RuntimeError):
    """Generation found something it cannot document; the build stops rather than guess."""


# --------------------------------------------------------------------------------------------
# Markdown helpers
# --------------------------------------------------------------------------------------------

_CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.DOTALL)
# Characters Python-Markdown lets a backslash escape; < and > become entities instead.
_ESCAPE = re.compile(r"([\\*_\[\]#])")
_ENTITIES = {"<": "&lt;", ">": "&gt;"}


def _escape_plain(text: str, *, pipes: bool) -> str:
    text = _ESCAPE.sub(r"\\\1", text)
    text = re.sub(r"[<>]", lambda m: _ENTITIES[m.group(0)], text)
    # The tables extension reads \| as a literal pipe; in prose a pipe needs nothing.
    return text.replace("|", "\\|") if pipes else text


def md_text(text: str, *, pipes: bool = False) -> str:
    """``text`` safe for Markdown prose: specials escaped outside `code spans`, which are kept."""
    out: list[str] = []
    pos = 0
    for found in _CODE_SPAN.finditer(text):
        out.append(_escape_plain(text[pos : found.start()], pipes=pipes))
        out.append(found.group(0))
        pos = found.end()
    out.append(_escape_plain(text[pos:], pipes=pipes))
    return "".join(out)


def md_cell(text: str) -> str:
    """``text`` safe for one table cell: one line, Markdown specials and pipes escaped."""
    one_line = " ".join(part.strip() for part in text.strip().splitlines() if part.strip())
    return md_text(one_line, pipes=True) or "-"


def md_code(text: str) -> str:
    """``text`` as an inline code span that survives inside a table cell."""
    one_line = " ".join(text.split())
    fence = "``" if "`" in one_line else "`"
    pad = " " if one_line.startswith("`") or one_line.endswith("`") else ""
    return f"{fence}{pad}{one_line}{pad}{fence}"


def md_block(text: str) -> str:
    """Multi-line prose (a docstring or tool description) as Markdown paragraphs and lists."""
    lines: list[str] = []
    in_list = False
    for raw in inspect.cleandoc(text.replace("``", "`")).splitlines():
        line = raw.rstrip()
        is_item = bool(re.match(r"^\s*([-*]|\d+\.)\s", line))
        if is_item and not in_list and lines and lines[-1] != "":
            lines.append("")
        if not is_item and in_list and line:
            lines.append("")
        in_list = is_item or (in_list and bool(line))
        if is_item:
            marker, rest = re.match(r"^\s*([-*]|\d+\.)\s+(.*)$", line).groups()  # type: ignore[union-attr]
            lines.append(f"{'-' if marker in '-*' else marker} {md_text(rest)}")
        else:
            lines.append(md_text(line.strip()))
    return "\n".join(lines).strip()


def table(headers: list[str], rows: list[list[str]]) -> str:
    """A Markdown table; cells must already be escaped (``md_cell``/``md_code``)."""
    if not rows:
        raise GenerationError(f"a table with columns {headers} has no rows")
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(out)


_ENV_NAME = re.compile(r"\bNOTESMCP_[A-Z0-9_]+(?:=\S*[^\s.,;])?")


def code_env_names(text: str) -> str:
    """``NOTESMCP_*`` names (and ``NAME=value``) in ``text`` as code spans."""
    return _ENV_NAME.sub(lambda m: f"`{m.group(0)}`", text)


def sentence(text: str) -> str:
    """``text`` with its first letter in upper case and the rest untouched."""
    return text[:1].upper() + text[1:]


def first_line(doc: str | None) -> str:
    """The first paragraph of a docstring on one line (reST ````code```` made Markdown), or ''."""
    if not doc:
        return ""
    text = inspect.cleandoc(doc).split("\n\n", 1)[0].replace("\n", " ").strip()
    return text.replace("``", "`")


def page(title: str, lead: str, intro: str, body: list[str]) -> str:
    """One generated page: title, a lead paragraph, the generated-from-code note, then sections."""
    parts = [f"# {title}", " ".join(lead.split()), _GENERATED_NOTE, intro.strip(), *body]
    text = "\n\n".join(p.strip("\n") for p in parts if p.strip()) + "\n"
    if len(text) < 500:
        raise GenerationError(f"the {title} page came out nearly empty")
    return text


# --------------------------------------------------------------------------------------------
# A clean environment for importing and building the app
# --------------------------------------------------------------------------------------------


@contextlib.contextmanager
def clean_environment() -> Iterator[Path]:
    """No developer settings: fresh config and working folders, no NOTESMCP_* variables.

    The same isolation ``tests/conftest.py`` applies: ``config.toml`` and ``.env`` are never read,
    the server zone is UTC, and only built-in providers are registered. Everything is restored on
    exit.
    """
    saved_env = dict(os.environ)
    saved_cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="notesmcp-docs-") as tmp:
        root = Path(tmp)
        restore: list[Callable[[], None]] = []
        # Every change is made inside the try and undone in reverse in the finally, so a failure
        # at any step (an import, the registry load, a page) leaves the caller's process as it
        # was: its NOTESMCP_* variables, working folder, config hooks and provider registry.
        try:
            (root / "config").mkdir()
            (root / "work").mkdir()
            restore.append(lambda: (os.environ.clear(), os.environ.update(saved_env)))
            for name in [n for n in os.environ if n.startswith("NOTESMCP_")]:
                del os.environ[name]
            os.environ["NOTESMCP_CONFIG_DIR"] = str(root / "config")
            restore.append(lambda: os.chdir(saved_cwd))
            os.chdir(root / "work")
            import notesmcp.config as config
            from notesmcp.registry import lookup

            saved_toml, saved_zone = config.config_toml_path, config.detect_local_zone
            saved_specs = lookup._SPECS

            def put_back() -> None:
                lookup._SPECS = saved_specs
                config.config_toml_path, config.detect_local_zone = saved_toml, saved_zone

            restore.append(put_back)
            config.config_toml_path = lambda: root / "config" / "absent-config.toml"
            config.detect_local_zone = lambda: "UTC"
            lookup.load(plugins=False)
            yield root
        finally:
            for undo in reversed(restore):
                undo()


@dataclass(frozen=True, slots=True)
class RouteInfo:
    method: str
    path: str
    handler: str
    tags: tuple[str, ...]
    scope: str | None
    mcp_tool: bool


@dataclass(frozen=True, slots=True)
class AppSnapshot:
    tools: tuple[dict[str, Any], ...]
    openapi: dict[str, Any]
    routes: tuple[RouteInfo, ...]


@functools.cache
def app_snapshot() -> AppSnapshot:
    """The published tool list, the OpenAPI document and the route table of the real app."""
    with clean_environment() as root:
        return asyncio.run(_snapshot(root))


async def _snapshot(root: Path) -> AppSnapshot:
    from veloce.contrib.mcp.server import MCPServer

    from notesmcp.aggregator.build import build_sources
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache.unified import UnifiedCache
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore
    from notesmcp.mcp_surface import mcp_mount_options
    from notesmcp.security.scope import declared_scope
    from notesmcp.web.app import create_app

    cache = UnifiedCache(path=":memory:")
    await cache.open()
    try:
        await cache.migrate()
        settings = Settings(sqlite_path=root / "work" / "notes.db")
        store = CredentialStore(cache=cache, master_key=None)
        sources = await build_sources(
            names=["local"], cache=cache, settings=settings, credential_store=store
        )
        service = AggregatorService(
            cache=cache, sources=sources, settings=settings, credential_store=store
        )
        app = create_app(service=service)
        # The full toolset, as a caller without a key limit sees it.
        server = MCPServer(app, **mcp_mount_options(Settings(mcp_toolset="full")))
        await server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "docs", "version": "0"},
                },
            }
        )
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            params = {"cursor": cursor} if cursor else {}
            answer = await server.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params}
            )
            if "error" in answer:
                raise GenerationError(f"tools/list failed: {answer['error']}")
            tools.extend(answer["result"]["tools"])
            cursor = answer["result"].get("nextCursor")
            if not cursor:
                break
        routes = tuple(
            RouteInfo(
                method=method,
                path=info.path_template or path,
                handler=info.handler.__name__,
                tags=tuple(info.tags or ()),
                scope=declared_scope(info.dependencies or ()),
                mcp_tool=bool(info.expose_as_mcp_tool),
            )
            for method, path, info in app.iter_routes(include_hidden=True)
        )
        return AppSnapshot(tools=tuple(tools), openapi=app.openapi(), routes=routes)
    finally:
        await cache.close()


# --------------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------------

# Settings groups, in page order. A field in none of them (a new one) lands in "Other settings";
# provider fields are grouped per provider from the registry.
_SETTING_GROUPS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "Storage and database",
        "Where the data lives and how long removed things are kept.",
        (
            "sqlite_path",
            "database_url",
            "database_pool_max",
            "database_handoff_wait_s",
            "attachments_path",
            "migration_backups_keep",
            "archive_retention_days",
            "idempotency_ttl_days",
        ),
    ),
    (
        "Web server and network",
        "How the web server listens and who can reach it.",
        (
            "web_host",
            "web_port",
            "access_mode",
            "public_url",
            "internet_via",
            "public_port",
            "caddy_internal_ca",
            "cookie_secure",
            "update_hour",
        ),
    ),
    (
        "Security and trust",
        "Who is trusted, and what the server may fetch from other sites.",
        (
            "api_key",
            "require_auth",
            "trusted_proxies",
            "trust_proxy_headers",
            "allow_unauthenticated_api",
            "disable_gating",
            "allowed_hosts",
            "webhooks_allow_private",
            "remote_images",
        ),
    ),
    ("Time zone", "Which zone decides the calendar day.", ("timezone", "display_timezone")),
    (
        "Sources and sync",
        "Which sources are enabled and how often they sync.",
        (
            "sources",
            "background_sync_interval_secs",
            "sync_max_items_per_run",
            "sync_deadline_secs",
            "stdio_background_sync",
            "dashboard_stale_secs",
            "dashboard_stale_task_days",
        ),
    ),
    (
        "MCP and records",
        "What agents see over MCP, and the limits on record reads.",
        (
            "mcp_toolset",
            "mcp_core_messaging",
            "records_max_response_chars",
            "records_failure_retention_days",
        ),
    ),
    ("Hooks", "Turning sync hooks and scheduled jobs on or off.", ("hooks", "hooks_disabled")),
    (
        "Logging",
        "What the server logs and how.",
        ("log_level", "log_format", "event_loop_watchdog"),
    ),
)

# Fields set only through code, never by a person.
_INTERNAL_FIELDS = frozenset({"provider_credentials"})

# Descriptions for fields that carry no comment in config.py (each checked against the code).
_FIELD_NOTES: Mapping[str, str] = {
    "sqlite_path": "The SQLite database file, used when `NOTESMCP_DATABASE_URL` is unset.",
    "display_timezone": (
        "IANA time zone name; an unknown name stops startup. Checked at startup, but nothing "
        "in this version of the server reads it after that (the calendar day follows "
        "`NOTESMCP_TIMEZONE`)."
    ),
    "web_host": "Address the web server (`notesmcp --web`) listens on.",
    "web_port": "Port the web server listens on (1 to 65535).",
    "public_url": (
        "This server's public address when `NOTESMCP_ACCESS_MODE` is `internet`: your own "
        "domain or the tunnel's address."
    ),
    "internet_via": (
        "How internet access arrives: `domain` (your own domain; the server runs Caddy in front "
        "of the public listener) or `tunnel`."
    ),
    "background_sync_interval_secs": "Seconds between background sync ticks (at least 1).",
    "sync_deadline_secs": (
        "Seconds one provider sync run may take. A run that reaches it stops cleanly, reports "
        '"partial", and the next run resumes from its checkpoint.'
    ),
    "dashboard_stale_secs": "Accepted, but not read by this version of the server.",
    "dashboard_stale_task_days": "Accepted, but not read by this version of the server.",
    "log_level": "The lowest level of log message written.",
    "hooks": (
        "Hooks and scheduled jobs on or off by name: a `[hooks]` table in `config.toml` "
        "(`name = false`), or a JSON object in the environment or `.env` "
        '(`{"wikilinks": false}`).'
    ),
    "hooks_disabled": (
        "Comma-separated names of hooks and scheduled jobs to turn off; wins over `[hooks]`."
    ),
    "sync_max_items_per_run": (
        "Most items one provider sync run writes. A run that reaches it stops cleanly, reports "
        '"partial", and the next run resumes from its checkpoint.'
    ),
    "stdio_background_sync": (
        "Whether a stdio session (`notesmcp` started by an MCP client) runs its own background "
        "sync. Turn it off when a central server already syncs the same database."
    ),
    "github_owners": (
        "Comma-separated `owner` or `owner/repo` values to scan for issues assigned to you; an "
        "`owner` alone means every repository of that organisation or of your own account, or "
        "the public repositories of another user."
    ),
    "mcp_toolset": (
        "How many MCP tools to publish: `full` (all), `core` (the daily-driver tools) or "
        "`search` (three discovery tools). Smaller sets cost agents less context per session."
    ),
    "notion_parent_property": (
        'Notion relation property that holds an item\'s parent. Unset: "Parent item" when the '
        "database has it; when set, the property must exist."
    ),
    "notion_blocked_by_property": (
        'Notion relation property that holds what blocks an item. Unset: "Blocked by" when the '
        "database has it; when set, the property must exist."
    ),
    "notion_blocking_property": (
        'Notion relation property that holds what an item blocks. Unset: "Blocking" when the '
        "database has it; when set, the property must exist."
    ),
    "log_format": "`text` for readable lines, `json` for one JSON object per line.",
}

# Comment lines in config.py that head a group of fields rather than describe the next one.
_COMMENT_HEADERS = (
    "Multi-source aggregator",
    "Who is trusted (security/trust.py builds its TrustPolicy from these, once per app). "
    "They are settings, so .env and config.toml set them as the environment does.",
)

# Defaults computed at startup: what they resolve to, in words.
_FACTORY_DEFAULTS: Mapping[str, str] = {
    "sqlite_path": "`notes.db` in the platform's user data folder for `notesmcp`",
    "display_timezone": "the value of `NOTESMCP_TIMEZONE`",
    "timezone": "this computer's zone (UTC when it cannot be found)",
    "attachments_path": "an `attachments` folder beside the database",
    "hooks": "built-in hooks on, others off",
}

# Variables read straight from the environment, not through Settings (config.OTHER_ENV_VARS).
_OTHER_ENV_NOTES: Mapping[str, str] = {
    "NOTESMCP_CONFIG_DIR": (
        "The config folder: where `config.toml` and `master.key` are read from. Default: the "
        "platform's user config folder for `notesmcp`."
    ),
    "NOTESMCP_MASTER_KEY": (
        "The master key that encrypts saved credentials. It wins over `master.key` in the config "
        "folder; with neither, a key is generated and written to `master.key` on first start."
    ),
    "NOTESMCP_PLUGINS": (
        "`1`, `true`, `yes` or `on` loads source providers from installed packages (entry-point "
        "group `notesmcp.providers`). A plugin runs inside the server with access to everything."
    ),
    "NOTESMCP_BRIDGE_KEY": (
        "The API key the desktop app's `--mcp-bridge --url` mode sends, kept out of the process "
        "list (instead of `--key`)."
    ),
    "NOTESMCP_SERVICE": "Set by the systemd unit of a system install; you do not set it.",
    "NOTESMCP_UPDATE_SOURCE": (
        "Where a packaged build looks for updates, instead of its built-in source."
    ),
    "NOTESMCP_AGENT_TOKEN": (
        "Set by NotesMCP for a Codex agent process it starts: the key that process calls this "
        "server's MCP endpoint with."
    ),
    "NOTESMCP_CODEX_TOKEN": (
        "Named in the command NotesMCP shows for attaching a terminal to a running Codex agent."
    ),
}


def _settings_comments() -> dict[str, str]:
    """The comment block right above each ``Settings`` field in config.py, as one line each."""
    source = CONFIG_PY.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source)
    settings = next(
        (n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings"), None
    )
    if settings is None:
        raise GenerationError(f"class Settings not found in {CONFIG_PY}")
    found: dict[str, str] = {}
    for node in settings.body:
        if not (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)):
            continue
        block: list[str] = []
        index = node.lineno - 2
        while index >= 0 and lines[index].strip().startswith("#"):
            block.insert(0, lines[index].strip().lstrip("#").strip())
            index -= 1
        text = " ".join(block)
        for header in _COMMENT_HEADERS:
            if text.startswith(header):
                text = text[len(header) :].strip()
        text = re.sub(r"^env: NOTESMCP_[A-Z0-9_]+ [—-] ", "", text)
        text = text.replace("``", "`")
        if text:
            found[node.target.id] = text[0].upper() + text[1:]
    return found


def _type_words(annotation: Any) -> str:
    """A field's type in plain words."""
    from pydantic import SecretStr

    origin = get_origin(annotation)
    if origin is Literal:
        return "one of " + ", ".join(md_code(str(v)) for v in get_args(annotation))
    if origin in (Union, UnionType):
        inner = [a for a in get_args(annotation) if a is not type(None)]
        return " or ".join(_type_words(a) for a in inner)
    if origin is dict:
        key, value = get_args(annotation)
        return f"table of {_type_words(key)} to {_type_words(value)}"
    names = {
        str: "text",
        int: "integer",
        float: "number",
        bool: "true or false",
        Path: "path",
        SecretStr: "text (secret)",
    }
    if annotation in names:
        return names[annotation]
    raise GenerationError(f"no plain-words name for the settings type {annotation!r}")


def _default_words(name: str, field: Any) -> str:
    """A field's default for the table; a secret's value is never shown."""
    from pydantic import SecretStr
    from pydantic_core import PydanticUndefined

    if name in _FACTORY_DEFAULTS:
        return md_cell(_FACTORY_DEFAULTS[name])
    if field.default_factory is not None:
        value = field.default_factory()
    elif field.default is PydanticUndefined:
        return "required"
    else:
        value = field.default
    if SecretStr in (field.annotation, *get_args(field.annotation)):
        return "unset" if value is None else "(secret)"
    if value is None:
        return "unset"
    if isinstance(value, bool):
        return md_code("true" if value else "false")
    if isinstance(value, str) and value == "":
        return 'empty (`""`)'
    if isinstance(value, dict | list) and not value:
        return "empty"
    return md_code(str(value))


@dataclass(frozen=True, slots=True)
class _SettingRow:
    env_var: str
    key: str | None  # the config.toml key; None for a variable read only from the environment
    type_words: str
    default: str
    description: str


def _provider_pattern_note(name: str) -> str | None:
    """Descriptions of the per-provider timeout, stale and rate-limit overrides."""
    from notesmcp.core.models import LOCAL_SOURCE
    from notesmcp.registry import lookup

    for suffix in ("_request_timeout", "_stale_secs", "_ratelimit_floor"):
        if not name.endswith(suffix):
            continue
        prefix = name.removesuffix(suffix)
        members = [s for s in lookup.specs() if s.name == prefix or s.family == prefix]
        if not members:
            return None
        titles = ", ".join(s.title for s in members)
        if suffix == "_request_timeout":
            return f"Seconds an HTTP request to {titles} may take before it fails."
        if suffix == "_stale_secs":
            if prefix == LOCAL_SOURCE:
                return "Not used: local storage is never synced, so it never goes stale."
            policy = sorted({s.sync.stale_secs for s in members})
            return (
                f"Seconds after the last sync before {titles} syncs again in the background; "
                f"`0` turns background sync off. Unset: the provider's own value "
                f"({' or '.join(str(p) for p in policy)} s)."
            )
        policy = sorted({s.sync.ratelimit_floor for s in members})
        return (
            f"Requests kept in reserve: a sync of {titles} stops while the service reports fewer "
            f"requests left than this. Unset: the provider's own value "
            f"({' or '.join(str(p) for p in policy)})."
        )
    return None


def _setting_rows() -> tuple[dict[str, _SettingRow], dict[str, str]]:
    """Every Settings field as a row, plus the provider credential variables with no field."""
    from notesmcp.config import _ENVIRONMENT_ONLY, Settings
    from notesmcp.registry import lookup

    comments = _settings_comments()
    credentials = {f.env_var: (spec, f) for spec in lookup.specs() for f in spec.credentials.fields}
    rows: dict[str, _SettingRow] = {}
    for name, field in Settings.model_fields.items():
        if name in _INTERNAL_FIELDS:
            continue
        env_var = f"NOTESMCP_{name.upper()}"
        credential = credentials.get(env_var)
        description = _provider_pattern_note(name) or _FIELD_NOTES.get(name) or comments.get(name)
        if description is None and credential is not None:
            spec, cred = credential
            description = f"{spec.title}: {cred.label}." + (
                f" {cred.help_text}" if cred.help_text else ""
            )
        if description is None:
            raise GenerationError(
                f"setting {name} has no description: add a comment above it in config.py"
            )
        if name in _ENVIRONMENT_ONLY:
            description += (
                " Read from the process environment only: a `.env` or `config.toml` that sets "
                "it stops startup."
            )
        rows[name] = _SettingRow(
            env_var=env_var,
            key=name,
            type_words=_type_words(field.annotation),
            default=_default_words(name, field),
            description=description,
        )
    unflattened = {
        env_var: f"{spec.title}: {cred.label}." + (f" {cred.help_text}" if cred.help_text else "")
        for env_var, (spec, cred) in credentials.items()
        if env_var.removeprefix("NOTESMCP_").lower() not in Settings.model_fields
    }
    return rows, unflattened


def _setting_table(rows: list[_SettingRow]) -> str:
    return table(
        ["Variable", "Type", "Default", "Description"],
        [
            [md_code(r.env_var), md_cell(r.type_words), r.default, md_cell(r.description)]
            for r in sorted(rows, key=lambda r: r.env_var)
        ],
    )


def settings_page() -> str:
    """reference/settings.md"""
    with clean_environment():
        from notesmcp.config import _IGNORED, _RETIRED, OTHER_ENV_VARS, _retired_advice
        from notesmcp.registry import lookup

        rows, unflattened = _setting_rows()
        body: list[str] = []
        placed: set[str] = set()
        for title, blurb, names in _SETTING_GROUPS:
            missing = [n for n in names if n not in rows]
            if missing:
                raise GenerationError(f"settings group {title!r} names unknown fields {missing}")
            body.append(f"## {title}\n\n{blurb}\n\n{_setting_table([rows[n] for n in names])}")
            placed.update(names)
        # One section per provider (a family such as the file feeds shares its own fields).
        for spec in lookup.specs():
            prefixes = {spec.name}
            names = sorted(
                n for n in rows if n not in placed and any(n.startswith(f"{p}_") for p in prefixes)
            )
            own_creds = {f.env_var for f in spec.credentials.fields if f.env_var in unflattened}
            if not names and not own_creds:
                continue
            section = [_setting_table([rows[n] for n in names])] if names else []
            if own_creds:
                section.append(
                    "Also read for this source (an environment variable, `.env` or `config.toml` "
                    "key, with no setting of its own):\n\n"
                    + table(
                        ["Variable", "Description"],
                        [[md_code(v), md_cell(unflattened[v])] for v in sorted(own_creds)],
                    )
                )
            body.append(f"## {md_text(spec.title)}\n\n" + "\n\n".join(section))
            placed.update(names)
        families = sorted({s.family for s in lookup.specs() if s.family})
        for family in families:
            names = sorted(n for n in rows if n not in placed and n.startswith(f"{family}_"))
            if not names:
                continue
            titles = ", ".join(s.title for s in lookup.specs() if s.family == family)
            body.append(
                f"## Shared by {md_text(titles)}\n\n"
                f"These sources share one set of sync settings.\n\n"
                f"{_setting_table([rows[n] for n in names])}"
            )
            placed.update(names)
        rest = sorted(set(rows) - placed)
        if rest:
            body.append("## Other settings\n\n" + _setting_table([rows[n] for n in rest]))

        body.append(
            "## Variables read only from the environment\n\n"
            "These are not settings: `.env` and `config.toml` do not set them.\n\n"
            + table(
                ["Variable", "Description"],
                [
                    [md_code(v), md_cell(_OTHER_ENV_NOTES.get(v, "Read from the environment."))]
                    for v in sorted(OTHER_ENV_VARS)
                ],
            )
        )

        retired_rows = []
        for name in sorted(_RETIRED):
            variable = md_code(f"NOTESMCP_{name.upper()}")
            if name == "storage_backend":
                for value in ("sqlite", "postgres", "<name>"):
                    advice = _retired_advice(name, value)
                    retired_rows.append(
                        [
                            f"{variable} = {md_code(value)}",
                            md_cell(sentence(code_env_names(str(advice)))),
                        ]
                    )
            else:
                retired_rows.append(
                    [variable, md_cell(sentence(code_env_names(str(_retired_advice(name, "")))))]
                )
        body.append(
            "## Retired settings\n\n"
            "These names are no longer read. Found in the environment, `.env` or `config.toml`, "
            "each one stops startup with a message naming its replacement (the value is never "
            "shown).\n\n" + table(["Retired", "What to do instead"], retired_rows)
        )
        body.append(
            "## Ignored `config.toml` keys\n\n"
            "These keys once meant something and are now ignored: a `config.toml` that still has "
            "one starts with a warning.\n\n" + ", ".join(md_code(k) for k in sorted(_IGNORED))
        )

    lead = """
Every setting the server reads, with its environment variable, type, default and meaning. You
need this page when you configure a server by hand: in a shell, a `.env` file, a container or a
`config.toml`. Most people set these through Setup and Settings in the app instead.
"""
    intro = """
## Where settings come from

The first place that sets a value wins:

1. The process environment (`NOTESMCP_*` variables).
2. A `.env` file in the folder the server is started from.
3. `config.toml` in the config folder (`NOTESMCP_CONFIG_DIR`, the same folder as `master.key`).
4. The defaults below.

In `config.toml` a setting's key is its variable name without `NOTESMCP_`, in lower case:
`NOTESMCP_WEB_PORT` is `web_port`. Provider credentials may be given there too.

```toml
# config.toml
web_port = 8765
sources = "local,github"
log_level = "INFO"

[hooks]
wikilinks = false
```

!!! warning "Startup stops on a bad configuration"
    A `config.toml` that cannot be read, names an unknown key or holds a value of the wrong type
    stops startup with a message naming the key (never its value). A retired setting also stops
    startup (see [Retired settings](#retired-settings)). An unknown `NOTESMCP_*` variable only
    logs a warning that lists the names nothing reads.

Run `notesmcp --doctor` to print the settings the server resolved, with secrets redacted.
"""
    return page("Settings", lead, intro, body)


# --------------------------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------------------------


class _ParserCaptured(Exception):
    def __init__(self, parser: argparse.ArgumentParser) -> None:
        super().__init__("parser captured")
        self.parser = parser


def capture_parser() -> argparse.ArgumentParser:
    """The ``notesmcp`` parser exactly as ``entrypoint.main`` builds it, without running it."""
    from notesmcp import entrypoint

    original = argparse.ArgumentParser.parse_args

    def capture(self: argparse.ArgumentParser, *args: Any, **kwargs: Any) -> Any:
        raise _ParserCaptured(self)

    argparse.ArgumentParser.parse_args = capture  # type: ignore[method-assign]
    try:
        entrypoint.main([])
    except _ParserCaptured as captured:
        return captured.parser
    finally:
        argparse.ArgumentParser.parse_args = original  # type: ignore[method-assign]
    raise GenerationError("entrypoint.main returned without parsing its arguments")


def _option_rows(parser: argparse.ArgumentParser) -> list[list[str]]:
    exclusive = {
        id(action): group
        for group in parser._mutually_exclusive_groups
        for action in group._group_actions
    }
    rows: list[list[str]] = []
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction | argparse._SubParsersAction):
            continue
        if action.option_strings:
            names = ", ".join(
                md_code(f"{o} {action.metavar or action.dest.upper()}")
                if action.nargs != 0
                else md_code(o)
                for o in action.option_strings
            )
        else:
            names = md_code(action.metavar or action.dest)
        help_text = (action.help or "").replace("%(default)s", str(action.default))
        notes: list[str] = []
        if action.choices is not None:
            notes.append("Choices: " + ", ".join(md_code(str(c)) for c in action.choices) + ".")
        if action.required:
            notes.append("Required.")
        if id(action) in exclusive:
            notes.append("Mode flag.")
        default = (
            md_code(str(action.default))
            if action.default not in (None, False) and action.nargs != 0
            else "-"
        )
        rows.append([names, md_cell(help_text) + (" " + " ".join(notes) if notes else ""), default])
    return rows


def _subcommands(parser: argparse.ArgumentParser) -> list[tuple[str, str, argparse.ArgumentParser]]:
    found: list[tuple[str, str, argparse.ArgumentParser]] = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            helps = {c.dest: c.help or "" for c in action._choices_actions}
            for name, sub in action.choices.items():
                found.append((name, helps.get(name, ""), sub))
    return found


def _command_sections(parser: argparse.ArgumentParser, words: list[str], level: int) -> list[str]:
    sections: list[str] = []
    for name, help_text, sub in _subcommands(parser):
        command = [*words, name]
        heading = "#" * level + " " + md_code(" ".join(command))
        text = [heading, md_block(sub.description or help_text)]
        children = _subcommands(sub)
        rows = _option_rows(sub)
        usage = sub.format_usage().strip().removeprefix("usage: ")
        text.append(f"```text\n{' '.join(usage.split())}\n```")
        if rows:
            text.append(table(["Option", "What it does", "Default"], rows))
        if children:
            text.append(
                "Subcommands: "
                + ", ".join(md_code(" ".join([*command, c[0]])) for c in children)
                + "."
            )
        sections.append("\n\n".join(text))
        sections.extend(_command_sections(sub, command, min(level + 1, 4)))
    return sections


def cli_page() -> str:
    """reference/cli.md"""
    with clean_environment():
        parser = capture_parser()
    usage = " ".join(parser.format_usage().strip().removeprefix("usage: ").split())
    body = [
        "## Usage",
        f"```text\n{usage}\n```",
        md_block(parser.description or ""),
        "Run `notesmcp` with no flag to start the stdio MCP server, the mode MCP clients start "
        "themselves. The flags marked as mode flags below each pick another mode; give at most "
        "one of them.",
        "## Examples",
        "\n\n".join(
            f"{md_text(what)}:\n\n```bash\n{command}\n```"
            for what, command in _checked_examples(parser)
        ),
        "## Options",
        table(["Option", "What it does", "Default"], _option_rows(parser)),
        "## Commands",
        *_command_sections(parser, ["notesmcp"], 3),
    ]
    lead = (
        "Every flag and command of the `notesmcp` program, read from its argument parser. You "
        "need this page to run the server by hand, script a backup or key, move a database, or "
        "connect an agent session you run yourself. Settings such as the port come from "
        "[settings](settings.md), not flags."
    )
    return page("Command line", lead, "", body)


# Examples shown on the page; each is parsed with the real parser, so a renamed flag fails the
# build instead of leaving a command that no longer works.
_CLI_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("Start the web app, dashboard and HTTP MCP endpoint", "notesmcp --web"),
    (
        "Create an API key for an AI tool, valid for 90 days (printed once)",
        'notesmcp --mint-key "Claude Code" --scope write --kind agent --expires-days 90',
    ),
    (
        "Write a consistent copy of the database to a new file",
        "notesmcp --backup ~/notes-backup.db",
    ),
    ("Check the configuration and run migrations", "notesmcp --doctor"),
    (
        "Copy everything into a Postgres database (stop the server first)",
        "notesmcp db copy --to postgresql://USER:PASSWORD@db.example.com/notesmcp",
    ),
)


def _checked_examples(parser: argparse.ArgumentParser) -> tuple[tuple[str, str], ...]:
    for _what, command in _CLI_EXAMPLES:
        words = shlex.split(command)
        try:
            parser.parse_args(words[1:])
        except SystemExit as exc:
            raise GenerationError(f"the CLI example {command!r} no longer parses") from exc
    return _CLI_EXAMPLES


# --------------------------------------------------------------------------------------------
# MCP tools
# --------------------------------------------------------------------------------------------


def hint_words(notes: Mapping[str, Any]) -> list[str]:
    """A tool's MCP annotations in words; only the hints it sets to true, plus read or write."""
    words = ["read-only" if notes.get("readOnlyHint") else "writes"]
    if notes.get("destructiveHint") and not notes.get("readOnlyHint"):
        words.append("destructive")
    if notes.get("idempotentHint"):
        words.append("idempotent")
    if notes.get("openWorldHint"):
        words.append("reaches other services")
    return words


def schema_type(node: Mapping[str, Any], defs: Mapping[str, Any]) -> str:
    """A JSON Schema node's type in short words: ``string``, ``array of integer``, ``a, b``."""
    ref = node.get("$ref")
    if isinstance(ref, str):
        target = defs.get(ref.rsplit("/", 1)[-1])
        return schema_type(target, defs) if isinstance(target, Mapping) else "object"
    if "enum" in node:
        return "one of " + ", ".join(md_code(json.dumps(v)) for v in node["enum"])
    if "const" in node:
        return md_code(json.dumps(node["const"]))
    for key in ("anyOf", "oneOf"):
        if key in node:
            parts = [schema_type(n, defs) for n in node[key] if n.get("type") != "null"]
            nullable = any(n.get("type") == "null" for n in node[key])
            text = " or ".join(dict.fromkeys(parts)) or "null"
            return f"{text} or null" if nullable else text
    kind = node.get("type")
    if isinstance(kind, list):
        return " or ".join(str(k) for k in kind)
    if kind == "array":
        items = node.get("items")
        return f"array of {schema_type(items, defs)}" if isinstance(items, Mapping) else "array"
    if isinstance(kind, str):
        return kind
    return "any"


def _argument_rows(schema: Mapping[str, Any]) -> list[list[str]]:
    defs = schema.get("$defs") or schema.get("definitions") or {}
    required = set(schema.get("required") or ())
    rows = []
    for name, node in sorted((schema.get("properties") or {}).items()):
        default = md_code(json.dumps(node["default"])) if "default" in node else "-"
        description = node.get("description") or ""
        rows.append(
            [
                md_code(name),
                md_cell(schema_type(node, defs)),
                "yes" if name in required else "no",
                default,
                md_cell(description) if description else "-",
            ]
        )
    return rows


def _tag_title(tag: str) -> str:
    words = tag.replace("-", " ").replace("_", " ")
    return re.sub(r"\bapi\b", "API", words[:1].upper() + words[1:], flags=re.IGNORECASE)


def mcp_tools_page() -> str:
    """reference/mcp-tools.md"""
    from notesmcp.mcp_surface import CORE_TOOLS, MESSAGING_TOOLS

    snapshot = app_snapshot()
    by_handler: dict[str, RouteInfo] = {}
    for route in snapshot.routes:
        if route.mcp_tool:
            by_handler.setdefault(route.handler, route)
    groups: dict[str, list[dict[str, Any]]] = {}
    for tool in snapshot.tools:
        route = by_handler.get(tool["name"])
        if route is None:
            raise GenerationError(f"MCP tool {tool['name']} has no route behind it")
        groups.setdefault(route.tags[0] if route.tags else "other", []).append(tool)
    names = {t["name"] for t in snapshot.tools}
    if "find_items" not in names:
        raise GenerationError("the tool list has no find_items: the app was not built right")
    unknown_core = sorted((CORE_TOOLS | MESSAGING_TOOLS) - names)
    if unknown_core:
        raise GenerationError(
            f"mcp_surface names tools the server does not publish: {unknown_core}"
        )

    index_rows = []
    sections = []
    for tag in sorted(groups):
        tools = sorted(groups[tag], key=lambda t: t["name"])
        sections.append(f"## {md_text(_tag_title(tag))}")
        for tool in tools:
            name = tool["name"]
            route = by_handler[name]
            notes = tool.get("annotations") or {}
            hints = hint_words(notes)
            core = name in CORE_TOOLS
            index_rows.append(
                [
                    f"[{md_code(name)}](#{name})",
                    md_cell(tool.get("title") or ""),
                    md_cell(_tag_title(tag)),
                    hints[0],
                    "yes" if core else "no",
                ]
            )
            part = [
                f"### {name}",
                f"**{md_text(tool.get('title') or name)}**. "
                f"HTTP: {md_code(route.method + ' ' + route.path)}. "
                + f"Hints: {', '.join(hints)}. "
                + (
                    "In the `core` toolset."
                    if core
                    else "In the `core` toolset with `NOTESMCP_MCP_CORE_MESSAGING=1`."
                    if name in MESSAGING_TOOLS
                    else "Not in the `core` toolset."
                ),
                md_block(tool.get("description") or ""),
            ]
            rows = _argument_rows(tool.get("inputSchema") or {})
            headers = ["Argument", "Type", "Required", "Default", "Description"]
            if rows and all(row[-1] == "-" for row in rows):
                headers, rows = headers[:-1], [row[:-1] for row in rows]
            part.append(table(headers, rows) if rows else "No arguments.")
            sections.append("\n\n".join(part))

    lead = f"""
Every tool the NotesMCP MCP server publishes, with its arguments. You need this page when you
write prompts or code against the tools, or decide which toolset and key limits to give an
agent. The server publishes {len(snapshot.tools)} tools in the full toolset.
"""
    toolsets = table(
        ["Toolset", "What agents see"],
        [
            ["`full`", "Every tool on this page (the default)."],
            [
                "`core`",
                f'Only the {len(CORE_TOOLS)} tools marked "core" below, and with '
                f"`NOTESMCP_MCP_CORE_MESSAGING=1` the {len(MESSAGING_TOOLS)} messaging tools too.",
            ],
            [
                "`search`",
                "Three discovery tools (`search_tools`, `describe_tools`, `run_tools`) that look "
                "up and run the others on demand.",
            ],
        ],
    )
    intro = f"""
Each tool is also a REST route: the line under each tool name gives the method and path. Over
HTTP, an argument named in the path goes in the path and the others go in the query string (GET)
or the JSON body. The tool and the route run the same code.

## Toolsets

`NOTESMCP_MCP_TOOLSET` (see [settings](settings.md#mcp-and-records)) picks how much is published:

{toolsets}

An API key limited to projects or action groups sees fewer tools: a tool is listed only when the
key may call it (see [API keys and scopes](../ai/api-keys.md)).

## Hints

The hints are the MCP tool annotations a client may use to decide what to confirm with you:
**read-only** (changes nothing) or **writes**; **destructive** (can remove or overwrite data);
**idempotent** (repeating the same call has no further effect); **reaches other services**
(talks to a service other than this server). A hint not listed is false.

Errors come back as a tool result with `isError: true` and the error body described in
[error codes](errors.md).

## All tools

{table(["Tool", "Title", "Group", "Reads or writes", "Core"], sorted(index_rows))}
"""
    return page("MCP tools", lead, intro, sections)


# --------------------------------------------------------------------------------------------
# REST API
# --------------------------------------------------------------------------------------------

_HTTP_METHODS = ("get", "post", "put", "patch", "delete")


# Routes with no docstring, described from the code and comments around them in web/app.py.
_ENDPOINT_NOTES: Mapping[tuple[str, str], str] = {
    ("get", "/healthz"): (
        "Liveness probe: the process is up. Needs no key; answers `status`, the API revision, "
        "the server version and a random `instance_id`."
    ),
    ("get", "/readyz"): "Readiness probe: the database is reachable. Needs no key.",
    ("get", "/metrics"): (
        "Prometheus metrics. Behind the API-key gate like `/api/`: a caller on another computer "
        "sends an API key."
    ),
    ("post", "/settings/login"): (
        "Sign this browser in with the master key or the sign-in password."
    ),
    ("post", "/setup"): (
        "First-run setup: choose the sign-in password on this computer, guarded by a console token."
    ),
}


def _operation_summary(op: Mapping[str, Any], *, fallback: bool = True) -> str:
    """The route's summary. Where none was written OpenAPI repeats the handler's name, so the
    docstring's first line is used; with neither, the handler name in words (or '')."""
    summary = str(op.get("summary") or "")
    if summary and " " in summary:
        return summary
    described = first_line(op.get("description"))
    if described or not fallback:
        return described
    return summary.strip("_").replace("_", " ")


def _schema_link(path: str, tag: str, op: Mapping[str, Any]) -> str:
    """The path, linked to its operation on the schema page.

    Raw HTML on purpose: Redoc draws its anchors in the browser, so MkDocs cannot check them and
    would refuse a Markdown link to one.
    """
    operation_id = op.get("operationId")
    if not operation_id:
        raise GenerationError(f"{path} has no operationId to link to")
    href = f"../rest-api-schema/#{schema_operation_anchor(tag, str(operation_id))}"
    return f'<a href="{html.escape(href)}"><code>{html.escape(path)}</code></a>'


def rest_api_page() -> str:
    """reference/rest-api.md"""
    from notesmcp.core.paths import API_PREFIX, UI_PREFIX
    from notesmcp.security.actions import ACTION_GROUPS, GROUP_LABELS, SERVER_WIDE

    snapshot = app_snapshot()
    routes = {(r.method.lower(), r.path): r for r in snapshot.routes}
    group_of = {
        action: GROUP_LABELS[group]
        for group, actions in ACTION_GROUPS.items()
        for action in actions
    }
    tool_names = {t["name"] for t in snapshot.tools}

    api: dict[str, list[list[str]]] = {}
    ui_rows: list[list[str]] = []
    other_rows: list[list[str]] = []
    page_rows: list[str] = []
    count = 0
    for path in sorted(snapshot.openapi.get("paths", {})):
        for method in _HTTP_METHODS:
            op = snapshot.openapi["paths"][path].get(method)
            if op is None:
                continue
            count += 1
            route = routes.get((method, path))
            summary = md_cell(_operation_summary(op))
            if path.startswith(f"{API_PREFIX}/"):
                if route is None:
                    raise GenerationError(f"{method.upper()} {path} is in OpenAPI but not routed")
                action = route.handler
                group = group_of.get(action, "-")
                scope = route.scope or "-"
                if action in SERVER_WIDE:
                    scope += ", server-wide"
                tool = md_code(action) if route.mcp_tool and action in tool_names else "-"
                tag = (op.get("tags") or ["other"])[0]
                api.setdefault(tag, []).append(
                    [
                        method.upper(),
                        _schema_link(path.removeprefix(API_PREFIX), tag, op),
                        summary,
                        scope,
                        md_cell(group),
                        tool,
                    ]
                )
            elif path.startswith(f"{UI_PREFIX}/"):
                ui_rows.append([method.upper(), md_code(path), summary])
            elif method == "get" and (method, path) not in _ENDPOINT_NOTES:
                note = _operation_summary(op, fallback=False)
                page_rows.append(md_code(path) + (f": {md_text(note)}" if note else ""))
            else:
                text = _ENDPOINT_NOTES.get((method, path)) or _operation_summary(op)
                other_rows.append([method.upper(), md_code(path), md_cell(text)])
    if not api:
        raise GenerationError("the OpenAPI document has no /api/v1 routes")

    sections = []
    for tag in sorted(api):
        sections.append(
            f"### {md_text(_tag_title(tag))}\n\n"
            + table(
                ["Method", "Path", "What it does", "Scope", "Action group", "MCP tool"], api[tag]
            )
        )
    body = [
        f"## API routes (`{API_PREFIX}`)",
        f"Paths below are relative to `{API_PREFIX}`: `/queries/find-items` is "
        f"`{API_PREFIX}/queries/find-items`.",
        *sections,
        f"## Page read models (`{UI_PREFIX}`)",
        "These routes feed the web pages and the phone app. Their answers change with the pages, "
        "so do not build integrations on them; they are never MCP tools. Any key that may read "
        "can call them.",
        table(["Method", "Path", "What it does"], ui_rows),
        "## Other endpoints",
        "Health checks, metrics, the sign-in and setup forms, the desktop app's controls and the "
        "inbound webhook receiver (`/webhooks/{source}`, verified by the source's webhook "
        "secret; see [sources](sources.md)). Apart from `/metrics`, they sit outside the API-key "
        "gate: each checks its own token, password, session or signature, or needs none.",
        table(["Method", "Path", "What it does"], other_rows),
        "## Web pages",
        "The HTML pages of the web app. They load their data from the API routes above.",
        "\n".join(f"- {row}" for row in page_rows),
    ]
    lead = f"""
Every HTTP route of the NotesMCP web server (`notesmcp --web`), from its OpenAPI document:
{count} operations. You need this page to call the server from a script or another program.
The running server also serves this document at `/openapi.json`, behind the same API-key gate
as the routes.
"""
    intro = f"""
## Calling the API

Send an API key in either header:

```http
Authorization: Bearer YOUR_TOKEN
X-NotesMCP-API-Key: YOUR_TOKEN
```

A caller on the same computer (loopback) may leave the key out unless `NOTESMCP_REQUIRE_AUTH`
is on, with three limits: while managed agents exist on this server, a keyless `/api/` call needs
a signed-in session instead (`session_required`); a keyless call whose `Host` header names
another machine (one not in `NOTESMCP_ALLOWED_HOSTS`), or a change the browser marks as coming
from another site, is refused (`browser_request_refused`); and a request that carries the
browser's cookie and changes something must send `X-Requested-With: NotesMCP` or a JSON body
(`csrf_blocked`). Errors always answer with the body described in [error codes](errors.md).

```bash
curl -H "Authorization: Bearer YOUR_TOKEN" \\
  "https://notes.example.com{API_PREFIX}/queries/find-items?done=false&limit=20"
```

## Reading the tables

- **Path** opens the route's parameters, request body and answers on
  [REST API schema](rest-api-schema.md).
- **Scope** is the lowest key scope (`read`, `write` or `admin`) the route declares. A dash means
  the route declares none; the service behind it may still refuse a key (by project, kind or
  source). **server-wide** marks a route a key fenced to some projects cannot use: it answers
  as if the route's target did not exist.
- **Action group** is the group a key limited to action groups must hold to call the route, as
  the key dialog names it (see [API keys and scopes](../ai/api-keys.md)). A dash means the route
  is in no group, so only a key without an action limit may call it. Some routes need a further
  action for some arguments: completing or archiving through `update_item`, for example.
- **MCP tool** names the tool that runs the same code (see [MCP tools](mcp-tools.md)).
"""
    return page("REST API", lead, intro, body)


# --------------------------------------------------------------------------------------------
# REST API schema (the OpenAPI document, rendered by a copy of Redoc served from this site)
# --------------------------------------------------------------------------------------------

SCHEMA_FILE = "reference/openapi.json"
SCHEMA_PAGE = "reference/rest-api-schema.md"
_REDOC_SCRIPT = "redoc-2.5.4.standalone.js"
_SCHEMA_REF_PREFIX = "#/components/schemas/"

# The page loads Redoc and the document from this site only. Redoc 2.5.4 sends no telemetry, but
# it shows its logo from its own server: img-src keeps that (and anything else) off the page.
SCHEMA_PAGE_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'"
)


def _schema_refs(node: Any) -> Iterator[str]:
    """Every ``$ref`` inside an OpenAPI fragment."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                yield value
            else:
                yield from _schema_refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from _schema_refs(value)


def public_openapi() -> dict[str, Any]:
    """The OpenAPI document of the ``/api/v1`` routes, as ``reference/openapi.json`` publishes it.

    The page read models under ``/api/ui`` and the HTML pages are left out (only the server's own
    pages and the Android app read them), and so is every model no published route refers to.
    """
    from notesmcp.core.paths import API_PREFIX

    full = app_snapshot().openapi
    paths = {
        path: item
        for path, item in sorted(full.get("paths", {}).items())
        if path.startswith(f"{API_PREFIX}/")
    }
    if not paths:
        raise GenerationError("the OpenAPI document has no /api/v1 routes")
    unknown = set(full.get("components", {})) - {"schemas"}
    if unknown:
        raise GenerationError(f"OpenAPI components the schema page does not publish: {unknown}")
    available = full.get("components", {}).get("schemas", {})
    kept: dict[str, Any] = {}
    pending = list(_schema_refs(paths))
    while pending:
        ref = pending.pop()
        if not ref.startswith(_SCHEMA_REF_PREFIX):
            raise GenerationError(f"OpenAPI reference {ref} is not a shared model")
        name = ref.removeprefix(_SCHEMA_REF_PREFIX)
        if name in kept:
            continue
        if name not in available:
            raise GenerationError(f"OpenAPI reference {ref} does not resolve")
        kept[name] = available[name]
        pending.extend(_schema_refs(available[name]))
    tags = {tag for item in paths.values() for op in item.values() for tag in op.get("tags", [])}
    description = f"""
Every `{API_PREFIX}` route of the NotesMCP web server (`notesmcp --web`), generated from its code.

Send an API key as `Authorization: Bearer YOUR_TOKEN` or `X-NotesMCP-API-Key: YOUR_TOKEN`. A
caller on the same computer may leave it out, with the limits the
[REST API page](../rest-api/#calling-the-api) lists. An error answers with the body described in
[error codes](../errors/).
"""
    return {
        "openapi": full["openapi"],
        "info": {
            "title": "NotesMCP REST API",
            "version": full["info"]["version"],
            "description": description.strip(),
        },
        # Named, so a tool that imports this file never sends a key to the documentation's host.
        "servers": [
            {
                "url": "http://127.0.0.1:8765",
                "description": "NotesMCP on this computer; use your own server's address instead",
            }
        ],
        "security": [{"bearer": []}, {"apiKeyHeader": []}],
        "tags": [{"name": tag, "x-displayName": _tag_title(tag)} for tag in sorted(tags)],
        "paths": paths,
        "components": {
            "schemas": dict(sorted(kept.items())),
            "securitySchemes": {
                "bearer": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "An API key from Settings, as `nmcp_<prefix>.<secret>`.",
                },
                "apiKeyHeader": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-NotesMCP-API-Key",
                    "description": "The same key, for clients that drop `Authorization`.",
                },
            },
        },
    }


def schema_operation_anchor(tag: str, operation_id: str) -> str:
    """Where Redoc puts an operation on the schema page."""
    return f"tag/{tag}/operation/{operation_id}"


def public_openapi_text() -> str:
    """``reference/openapi.json``: stable key order, so a rebuild without changes is identical."""
    return json.dumps(public_openapi(), indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def rest_api_schema_page() -> str:
    """reference/rest-api-schema.md"""
    spec = public_openapi()
    count = sum(1 for item in spec["paths"].values() for method in _HTTP_METHODS if method in item)
    models = len(spec["components"]["schemas"])
    lead = f"""
The full schema of the server's {count} `/api/v1` operations: each one's parameters, request
body and answers, field by field, with {models} shared models. [REST API](rest-api.md) lists
the same routes with the key scope and action group each needs.
"""
    intro = """
Download the document as [openapi.json](openapi.json) to generate a client or load it into an API
tool. It names `http://127.0.0.1:8765` as the server: set your own server's address in the
tool before you give it an API key.

The running server serves the same routes at `/openapi.json` (with its page read models as well),
behind the API-key gate.
"""
    front = f"""---
hide:
  - navigation
  - toc
csp: "{SCHEMA_PAGE_POLICY}"
---
"""
    mount = f"""
<div id="redoc-schema" data-spec="../openapi.json"></div>
<noscript>This page needs JavaScript. Download <a href="../openapi.json">openapi.json</a>
instead.</noscript>
<script src="../../assets/vendor/{_REDOC_SCRIPT}"></script>
<script src="../../assets/redoc-init.js"></script>
"""
    return front + page("REST API schema", lead, intro, [mount])


# --------------------------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------------------------

# Capabilities that are not remote writes, in plain words; write capabilities use REMOTE_WRITES.
_CAPABILITY_WORDS: Mapping[str, str] = {
    "list_comments": "read comments",
    "search_remote": "search the service and import results",
    "webhook": "receive webhooks",
    "attachments": "show an item's attachments",
    "fetch_attachment": "download attachments through this server",
    "people": "list a project's people (assignees and @ mentions)",
    "labels": "add and remove labels",
    "set_repeat": "set a repeat rule",
}


def _capability_words(capability: Any) -> str:
    from notesmcp.registry.spec import CAPABILITY_VERBS, REMOTE_WRITES

    if capability.value in _CAPABILITY_WORDS:
        return _CAPABILITY_WORDS[capability.value]
    verbs = CAPABILITY_VERBS[capability]
    if len(verbs) == 1 and verbs[0] in REMOTE_WRITES:
        return REMOTE_WRITES[verbs[0]].action
    raise GenerationError(f"capability {capability.value} has no plain-words description")


def sources_page() -> str:
    """reference/sources.md"""
    with clean_environment():
        from notesmcp.core.models import LOCAL_SOURCE
        from notesmcp.registry import lookup
        from notesmcp.registry.spec import SourceKind
        from notesmcp.services.inbound_webhooks import DELIVERY_TTL

        specs = lookup.specs()
        summary_rows = []
        sections = []
        for spec in specs:
            kind = (
                "file feed (read-only)"
                if spec.kind is SourceKind.FILE_FEED
                else "this server"
                if spec.name == LOCAL_SOURCE
                else "service"
            )
            caps = sorted(_capability_words(c) for c in spec.capabilities)
            summary_rows.append(
                [
                    md_code(spec.name),
                    md_cell(spec.title),
                    kind,
                    md_code(spec.display.short_code),
                    "yes" if spec.webhook else "no",
                ]
            )
            facts = [
                ["Name", md_code(spec.name)],
                ["Title", md_cell(spec.title)],
                ["Kind", kind],
                ["Short code", md_code(spec.display.short_code)],
                [
                    "Can",
                    md_cell("; ".join(caps))
                    if caps
                    else (
                        "nothing beyond reading"
                        if spec.name != LOCAL_SOURCE
                        else "everything (items are stored on this server)"
                    ),
                ],
                [
                    "Background sync",
                    "never (nothing to sync)"
                    if spec.sync.stale_secs == 0
                    else f"every {spec.sync.stale_secs} s after the last sync, by default",
                ],
                [
                    "Rate-limit reserve",
                    str(spec.sync.ratelimit_floor) + " requests"
                    if spec.sync.ratelimit_floor
                    else "none",
                ],
                [
                    "Item reference",
                    "the service's own number" if spec.item_ref else "this server's `#number`",
                ],
            ]
            if spec.family:
                facts.append(["Shares settings with", md_code(spec.family) + " family"])
            if spec.webhook:
                facts.append(
                    [
                        "Webhooks",
                        md_cell(
                            f"POST `/webhooks/{spec.name}`, HMAC-verified with the "
                            f"`{spec.webhook.secret_field}` credential (deliveries are refused "
                            "until it is set); a delivery seen in the last "
                            f"{DELIVERY_TTL.days} days, by its "
                            f"`{spec.webhook.delivery_header}` header or the same body, is "
                            "dropped"
                        ),
                    ]
                )
            part = [f"## {md_text(spec.title)}", table(["", ""], facts)]
            if spec.credentials.fields:
                part.append(
                    "Credentials:\n\n"
                    + table(
                        ["Field", "Variable", "Kind", "Required", "Help"],
                        [
                            [
                                md_cell(f.label),
                                md_code(f.env_var),
                                {"secret": "secret", "text": "text", "list": "comma list"}[f.kind],
                                "yes" if f.required else "no",
                                md_cell(f.help_text or "-"),
                            ]
                            for f in spec.credentials.fields
                        ],
                    )
                )
            else:
                part.append("No credentials: nothing to connect.")
            sections.append("\n\n".join(part))
    lead = """
Every source provider built into this version, read from the provider registry: what each one
is, what NotesMCP can change in it, and which credentials it needs. You need this page to check
whether a source supports an action before you rely on it, or to set credentials by environment
variable. For setup steps, see [Sources](../sources/index.md).
"""
    intro = """
Credentials are normally entered in the app (Settings \u203a Sources) and stored encrypted. Each can
also come from its environment variable, `.env` or `config.toml` (see
[settings](settings.md)); a secret field is never shown back. `NOTESMCP_SOURCES` picks which
sources are enabled; unset, every source below is available.

`local` is this server's own store. A **service** is an account you sign in to; NotesMCP syncs
its items and sends your changes back where the source allows them. A **file feed** is a JSON
file NotesMCP reads; it is read-only. A sync downloads the file only when it has changed and
applies it whole: an item that is no longer in the file is removed here.
"""
    body = [
        "## At a glance",
        table(["Name", "Title", "Kind", "Short code", "Webhooks"], summary_rows),
        *sections,
    ]
    return page("Sources", lead, intro, body)


# --------------------------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------------------------

# Codes answered by the framework and the gates rather than an error class (each checked in code).
_GATE_NOTES: Mapping[str, str] = {
    "route_not_found": "No route at this path.",
    "method_not_allowed": "The path exists, but not for this HTTP method.",
    "bad_request": "The framework refused the request as malformed.",
    "too_large": "The request body is over the size limit; `details.limit_bytes` gives it.",
    "csrf_blocked": (
        "A request that carries the browser's cookie and changes something, without "
        "`X-Requested-With: NotesMCP` or a JSON body."
    ),
    "no_api_keys": "A caller from another computer while no API key has been created yet.",
    "missing_api_key": (
        "No key sent where one is needed: send `Authorization: Bearer ...` or `X-NotesMCP-API-Key`."
    ),
    "invalid_api_key": "The key is unknown, revoked or expired.",
    "browser_request_refused": (
        "A keyless request from this computer that looks like it came from a web page on "
        "another site or an unknown host name."
    ),
    "csrf_failed": (
        "A change to Settings, API keys, outbound webhooks or a source's credentials made with "
        "the browser's sign-in session, without a valid CSRF token."
    ),
    "unauthorized": "The framework refused the request as unauthenticated.",
    "sign_in_failed": "Wrong password or sign-in code.",
    "sign_in_codes_needed": (
        "Signing in with a password needs both a sign-in password and sign-in codes set up."
    ),
    "internal": "An unexpected error; the cause is logged and `details.request_id` names it.",
}


# Error classes whose docstring describes the code rather than the caller's view (checked in code).
_CLASS_NOTES: Mapping[str, str] = {
    "security.errors.SecurityError": (
        "A request refused for safety, for example an automation template that goes over one of "
        "its limits."
    ),
    "security.errors.Forbidden": "The request is not allowed; `message` says why.",
    "security.errors.SessionExpired": (
        "The browser's sign-in session expired or is missing. Answered with a redirect to the "
        "sign-in page, not an error body."
    ),
}


def _class_name(cls: type[Any]) -> str:
    return f"{cls.__module__.removeprefix('notesmcp.')}.{cls.__name__}"


def _import_error_modules() -> None:
    """Import every module that defines an error class, so the list never depends on what
    happened to be imported before (the app, the HTTP base, each provider's source code)."""
    from notesmcp.registry import lookup

    for module in ("notesmcp.web.app", "notesmcp.mcp_surface", "notesmcp.adapters.http_base"):
        importlib.import_module(module)
    for spec in lookup.specs():
        spec.load_source()


def _error_classes() -> list[type[Any]]:
    from notesmcp.core.errors import NotesMCPError

    _import_error_modules()
    found: list[type[Any]] = []
    stack: list[type[Any]] = [NotesMCPError]
    while stack:
        cls = stack.pop()
        found.append(cls)
        stack.extend(cls.__subclasses__())
    return [c for c in found if c is not NotesMCPError and c.__module__.startswith("notesmcp.")]


def errors_page() -> str:
    """reference/errors.md"""
    with clean_environment():
        from notesmcp.core.errors import error_body
        from notesmcp.mcp_surface import ERROR_CODES

        classes = _error_classes()
        rows = []
        class_codes = set()
        for cls in sorted(classes, key=lambda c: (c.code, _class_name(c))):
            class_codes.add(cls.code)
            doc = _CLASS_NOTES.get(_class_name(cls)) or first_line(cls.__dict__.get("__doc__"))
            if not doc:
                raise GenerationError(f"error class {_class_name(cls)} has no docstring")
            rows.append(
                [md_code(cls.code), str(cls.status), md_code(_class_name(cls)), md_cell(doc)]
            )
        if "not_found" not in class_codes:
            raise GenerationError("no not_found error class found")
        gate_rows = [
            [md_code(code), str(status), md_cell(_GATE_NOTES.get(code, "-"))]
            for code, status in sorted(ERROR_CODES.items())
            if code not in class_codes
        ]
        example = json.dumps(
            error_body(
                "stale_write",
                "item 01J0EXAMPLE changed since you read it (updated_at is "
                "2026-01-01T09:00:00Z); re-read and retry",
                {"item_id": "01J0EXAMPLE", "current_updated_at": "2026-01-01T09:00:00Z"},
            ),
            indent=2,
        )
    lead = """
Every error code the server answers with, its HTTP status and what it means. You need this page
to handle errors in a script, an integration or an agent prompt: match on `code`, never on the
message text.
"""
    fields = table(
        ["Field", "Meaning"],
        [
            ["`code`", "A stable machine-readable code from the tables below."],
            ["`message`", "A sentence for people; its wording may change between versions."],
            [
                "`details`",
                "Structured context, `{}` when there is none: for example the field a validation "
                "error names, or the id of the thing that changed.",
            ],
        ],
    )
    intro = f"""
## The error body

Every surface answers an error with the same JSON body: the REST API, the web pages' JSON
calls, and MCP tools (as a tool result with `isError: true`, the body as its text).

```json
{example}
```

{fields}

An error that says when to try again (a busy database, a rate limit) also sends a `Retry-After`
header. A code shared by several classes means the same thing to a caller; the class names show
where in the server it was raised.
"""
    body = [
        "## Domain errors",
        "Raised by the server's own code.",
        table(["Code", "HTTP", "Class", "Meaning"], rows),
        "## Framework and gate codes",
        "Answered by the web framework, the API-key gate and the sign-in forms rather than by an "
        "error class.",
        table(["Code", "HTTP", "Meaning"], gate_rows),
    ]
    return page("Error codes", lead, intro, body)


# --------------------------------------------------------------------------------------------
# The hook
# --------------------------------------------------------------------------------------------

PAGES: Mapping[str, Callable[[], str]] = {
    "reference/settings.md": settings_page,
    "reference/cli.md": cli_page,
    "reference/mcp-tools.md": mcp_tools_page,
    "reference/rest-api.md": rest_api_page,
    SCHEMA_PAGE: rest_api_schema_page,
    "reference/sources.md": sources_page,
    "reference/errors.md": errors_page,
}


def generate_all() -> dict[str, str]:
    """Every generated page by its path under the docs folder; raises if any cannot be built."""
    return {uri: build() for uri, build in PAGES.items()}


def on_files(files: Files, config: MkDocsConfig) -> Files:
    """Add the generated reference pages before MkDocs reads the nav."""
    from mkdocs.structure.files import File

    for uri, content in generate_all().items():
        existing = files.get_file_from_path(uri)
        if existing is not None:
            files.remove(existing)
        files.append(File.generated(config, uri, content=content))
    existing = files.get_file_from_path(SCHEMA_FILE)
    if existing is not None:
        files.remove(existing)
    files.append(File.generated(config, SCHEMA_FILE, content=public_openapi_text()))
    return files


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python documentation/_hooks/reference.py OUT_DIR")
    out = Path(sys.argv[1]).resolve()
    for uri, content in generate_all().items():
        target = out / uri
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(target)
    schema = out / SCHEMA_FILE
    schema.parent.mkdir(parents=True, exist_ok=True)
    schema.write_text(public_openapi_text(), encoding="utf-8")
    print(schema)
