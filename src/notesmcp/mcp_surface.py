"""What the MCP server shows to agents: tool profiles and the documented error codes.

Every tool's schema and description is loaded into every agent session, so the full catalogue
(about 101 KB; ``scripts/tool_listing_report.py`` measures it) is a real cost for sessions that
only need to read and write notes. The
``NOTESMCP_MCP_TOOLSET`` setting picks how much to publish:

* ``full``   every tool (default, unchanged).
* ``core``   the 20 tools an agent uses day to day, including every tool the server
             instructions name (so the primer never points at an unpublished tool).
* ``search`` three discovery tools (``search_tools`` / ``describe_tools`` / ``run_tools``) and
             nothing else; the agent looks up the rest on demand.
"""

from __future__ import annotations

import logging
import re
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import unquote

from veloce import JSONResponse, Request, Response, Veloce
from veloce._handler_plan import K_PARAM_MARKER, MK_BODY, build_plan
from veloce.contrib.mcp.plan_bridge import build_input_schema

from notesmcp.config import Settings, reveal
from notesmcp.core.errors import ConfigError, NotesMCPError, ValidationError
from notesmcp.core.paths import UI_PREFIX
from notesmcp.core.ulid import new_ulid
from notesmcp.mcp_argument_types import argument_slots, check_argument_types
from notesmcp.security.actions import SERVER_WIDE, actions_for, tool_actions
from notesmcp.security.api_keys import key_actor, verify
from notesmcp.security.errors import SecurityError
from notesmcp.security.mcp_sessions import LiveMcpSessions
from notesmcp.security.scope import (
    Actor,
    acting_as,
    bind_actor,
    current_actor,
    declared_scope,
    require_action,
    require_scope,
    require_unfenced,
)
from notesmcp.security.trust import TrustPolicy

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

logger = logging.getLogger(__name__)

__all__ = [
    "CORE_TOOLS",
    "ERROR_CODES",
    "http_mcp_options",
    "install_argument_check",
    "mcp_mount_options",
    "stdio_identity",
]

CORE_TOOLS: Final[frozenset[str]] = frozenset(
    {
        "create_item",
        "update_item",
        "get_item",
        "find_items",
        "search_items",
        "get_agent_context",
        "get_item_relationships",
        "create_link",
        "create_dependency",
        "list_projects",
        "list_tags",
        "list_sources",
        "register_agent",
        "get_current_agent",
        "list_agents",
        "send_message",
        "broadcast_message",
        "receive_messages",
        "ack_messages",
        "list_messages",
    }
)


def _domain_error_codes() -> dict[str, int]:
    """Code and status of every domain error class; a shared code shares its status."""
    # Imported for their error classes, so the walk below sees them.
    from notesmcp.services import guards, inbound_webhooks, settings, sources  # noqa: F401

    codes: dict[str, int] = {}
    stack: list[type[NotesMCPError]] = list(NotesMCPError.__subclasses__())
    while stack:
        cls = stack.pop()
        stack.extend(cls.__subclasses__())
        # Security errors are listed below by the codes their gates answer with.
        if not issubclass(cls, SecurityError):
            codes[cls.code] = cls.status
    return codes


# One error shape everywhere: {"code", "message", "details"}. These are the codes and statuses:
# every domain error class, the framework's own refusals, then the web guards and the key gate.
ERROR_CODES: Final[dict[str, int]] = {
    **_domain_error_codes(),
    "route_not_found": 404,
    "method_not_allowed": 405,
    "bad_request": 400,
    "too_large": 413,
    "rate_limited": 429,
    "csrf_blocked": 403,
    "no_api_keys": 401,
    "missing_api_key": 401,
    "invalid_api_key": 401,
    "browser_request_refused": 403,
    "session_required": 401,
    "csrf_failed": 403,
    "forbidden": 403,
    "unauthorized": 401,
    "sign_in_failed": 401,
    "sign_in_codes_needed": 409,
    "internal": 500,
}


@dataclass(frozen=True, slots=True)
class _RouteArguments:
    accepted: frozenset[str]
    required: tuple[str, ...]
    # Body arguments the schema types as boolean: their value must be true, false or null. A read
    # filter keeps taking a word for true, since some MCP clients send every argument as text.
    booleans: frozenset[str]
    has_body: bool
    scope: str | None
    # The route's name in a key's action list; the page read models count as reading.
    action: str
    # The handler slots tool arguments bind to, type-checked before Veloce binds them.
    slots: tuple[Any, ...]
    # Path parameters: over HTTP the path names them, so the query or body must not disagree.
    path: frozenset[str] = frozenset()


def _boolean_arguments(schema: dict[str, Any], body: frozenset[str]) -> frozenset[str]:
    """The ``body`` properties a schema publishes as a boolean (alone or with null)."""

    def types(prop: dict[str, Any]) -> set[str]:
        kind = prop.get("type")
        found = set(kind) if isinstance(kind, list) else {kind} if kind else set()
        for option in prop.get("anyOf", ()):
            found |= types(option)
        return found

    return frozenset(
        name
        for name, prop in schema.get("properties", {}).items()
        if name in body and "boolean" in (found := types(prop)) and found <= {"boolean", "null"}
    )


def _route_arguments(app: Veloce) -> dict[tuple[str, str], _RouteArguments]:
    """Accepted argument names per (method, path), as the MCP input schema advertises them."""
    table: dict[tuple[str, str], _RouteArguments] = {}
    for method, path, info in app.iter_routes(include_hidden=True):
        try:
            plan = info.handler_plan or build_plan(
                info.handler, path_params=frozenset(info.param_names)
            )
            schema = build_input_schema(plan, {}, info.path_template)
        except TypeError:
            continue  # variadic handlers have no fixed argument list to check
        body = frozenset(
            s.lookup_name or s.name
            for s in plan.slots
            if s.kind == K_PARAM_MARKER and s.marker_kind == MK_BODY
        )
        has_body = bool(body)
        template = info.path_template or path
        table[(method, template)] = _RouteArguments(
            frozenset(schema.get("properties", {})),
            tuple(schema.get("required", ())),
            _boolean_arguments(schema, body),
            has_body,
            declared_scope(info.dependencies or ()),
            "read" if template.startswith(f"{UI_PREFIX}/") else info.handler.__name__,
            argument_slots(plan.slots),
            frozenset(info.param_names),
        )
    return table


def install_argument_check(app: Veloce, *, api_prefixes: tuple[str, ...]) -> None:
    """Refuse unknown arguments: MCP tool arguments, REST JSON body keys, and the query
    parameters of routes under ``api_prefixes`` (page URLs keep theirs for the browser).

    A route's declared scope and the key's projects and actions are checked first, so a key
    without permission learns nothing about the arguments. An MCP call's argument types are
    checked here too: Veloce would refuse them later, but as plain text.
    """
    table: dict[tuple[str, str], _RouteArguments] = {}

    @app.before_request
    async def _reject_unknown_arguments(request: Request) -> None:
        if not table:
            table.update(_route_arguments(app))
        route = table.get((request.method, str(request.url_rule or "")))
        if route is None:
            return
        if route.scope is not None:
            require_scope(route.scope)
        checked, from_json = True, True
        if request.is_mcp or (
            route.has_body and "json" in (request.headers.get("content-type") or "")
        ):
            body = await request.json()
            supplied = body if isinstance(body, dict) else {}
        elif request.path.startswith(api_prefixes):
            # A misspelt filter would otherwise be ignored and return everything.
            supplied, from_json = dict.fromkeys(request.args.keys()), False
        else:
            supplied, checked = {}, False
        if request.is_mcp or request.path.startswith(api_prefixes):
            _require_route_action(route.action, supplied)
        if not checked:
            return
        missing = [name for name in route.required if name not in supplied]
        if request.is_mcp and missing:
            raise ValidationError(field=missing[0], reason="required argument is missing")
        unknown = sorted(set(supplied) - route.accepted)
        if unknown:
            raise ValidationError(
                field=unknown[0],
                reason=f"unknown argument {', '.join(unknown)}; accepted: "
                f"{', '.join(sorted(route.accepted)) or 'none'}",
            )
        if not request.is_mcp:
            _require_path_agrees(route.path, supplied, request)
        if from_json:
            _require_booleans(route.booleans, supplied)
        if request.is_mcp:
            check_argument_types(route.slots, supplied)


def _require_path_agrees(names: frozenset[str], supplied: dict[str, Any], request: Request) -> None:
    """A query or body key that repeats a path parameter must name the same thing as the path."""
    repeated = sorted(names & supplied.keys())
    if not repeated:
        return
    # Veloce fills request.path_params after the before_request hooks, so read the path here.
    path = _path_values(str(request.url_rule or ""), request.path)
    for name in repeated:
        value = supplied[name] if supplied[name] is not None else request.args.get(name)
        if str(value) != path.get(name):
            raise ValidationError(
                field=name, reason=f"the path already names {name}; drop it or match the path"
            )


def _path_values(template: str, path: str) -> dict[str, str]:
    """The values a route template's ``{name}`` parts take in ``path`` (unquoted)."""
    pattern = re.sub(r"\\\{(\w+)(?::[^}]*)?\\\}", r"(?P<\1>[^/]+)", re.escape(template))
    found = re.fullmatch(pattern, path)
    return {k: unquote(v) for k, v in found.groupdict().items()} if found else {}


def _require_booleans(names: frozenset[str], supplied: dict[str, Any]) -> None:
    """A boolean argument is a JSON true or false (or null), never a word or a number."""
    for name in sorted(names & supplied.keys()):
        value = supplied[name]
        if value is not None and not isinstance(value, bool):
            raise ValidationError(field=name, reason="must be true or false")


def _require_route_action(action: str, arguments: dict[str, Any]) -> None:
    """Refuse a fenced key a server-wide route, and a key with an action list what it leaves out."""
    actor = current_actor()
    if actor is None or action == "read":
        return
    if action in SERVER_WIDE:
        require_unfenced(f"not found: {action}")
    if actor.actions is not None:
        for needed in sorted(actions_for(action, arguments)):
            require_action(needed)


async def _tool_allowed(tool: Any, _principal: Any, *, core_only: bool) -> bool:
    """Whether the current caller may see and call ``tool`` (Veloce's principal is not used)."""
    if core_only and tool.name not in CORE_TOOLS:
        return False
    actor = current_actor()
    if actor is None:
        return True
    if actor.actions is not None and not tool_actions(tool.name) & actor.actions:
        return False
    return actor.fence is None or tool.name not in SERVER_WIDE


async def stdio_identity(
    app: Veloce, cache: UnifiedCache, settings: Settings
) -> AbstractContextManager[None]:
    """Who a stdio session acts as, held for the whole session.

    With ``NOTESMCP_API_KEY`` the session is that key: its prefix, scope and kind, re-checked on
    every tool call so a revoked or expired key stops working mid-session as it would over HTTP.
    Without one it is a write-scope agent (its changes go through review and the agent rules)
    whose prefix, ``stdio-<id>``, is unique to this process so two sessions can tell each other
    apart; with ``NOTESMCP_REQUIRE_AUTH`` a session without a key is refused, so a local agent
    cannot step around a fenced key by leaving it out.
    """
    token = reveal(settings.api_key) or None
    if not token and TrustPolicy.from_env().require_auth:
        raise ConfigError(
            "NOTESMCP_REQUIRE_AUTH is on: set NOTESMCP_API_KEY to the agent's key for this session"
        )
    if not token:
        actor = Actor(
            prefix=f"stdio-{new_ulid()[-8:].lower()}",
            label="stdio session",
            scope="write",
            kind="agent",
        )
        logger.info("stdio_identity", extra={"prefix": actor.prefix, "keyed": False})
        return acting_as(actor)
    key = await verify(cache, token=token)
    if key is None:
        raise ConfigError("NOTESMCP_API_KEY is not a valid key (unknown, revoked or expired)")

    @app.before_request
    async def _key_still_valid(request: Request) -> Response | None:
        if not request.is_mcp:
            return None
        current = await verify(cache, token=token)
        if current is not None:
            # A fence or action change, or a new sub-project, applies from the next call.
            bind_actor(await key_actor(cache, current))
            return None
        logger.warning("stdio_key_refused", extra={"prefix": key.prefix})
        return JSONResponse(
            {
                "code": "invalid_api_key",
                "message": "NOTESMCP_API_KEY was revoked or has expired.",
                "details": {},
            },
            status_code=401,
        )

    logger.info("stdio_identity", extra={"prefix": key.prefix, "keyed": True})
    return acting_as(await key_actor(cache, key))


def mcp_mount_options(settings: Settings) -> dict[str, Any]:
    """Keyword arguments for ``app.mount_mcp`` implementing the configured toolset."""
    core_only = settings.mcp_toolset == "core"

    async def tool_filter(tool: Any, principal: Any) -> bool:
        return await _tool_allowed(tool, principal, core_only=core_only)

    options: dict[str, Any] = {"tool_filter": tool_filter}
    if settings.mcp_toolset == "search":
        options["tool_search"] = True
    return options


def http_mcp_options(settings: Settings, live_sessions: LiveMcpSessions) -> dict[str, Any]:
    """``mcp_mount_options`` plus the ``Mcp-Session-Id`` lifecycle the HTTP transport needs.

    A keyless caller's identity is derived from its session id (``keyless_mcp_actor``); a
    stateless transport issues none, so every keyless caller would share one inbox. The issued
    ids are kept in ``live_sessions`` so the agents push channel can refuse a made-up one.
    """
    return {**mcp_mount_options(settings), "sessions": True, "session_backend": live_sessions}
