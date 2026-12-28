"""Typed access to what ``create_app`` stores on ``app.state``.

Veloce's ``app.state`` is an untyped dict. Everything the web layer reads from it goes through
these functions, so the keys and their types live in one place and handlers never call
``getattr(request.app.state, ...)`` with a string.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from veloce import Request

from notesmcp.aggregator import AggregatorService
from notesmcp.credentials.master_key import MasterKey
from notesmcp.security.mcp_sessions import LiveMcpSessions
from notesmcp.security.settings_store import AppSettingsStore

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.agents.wake_registry import WakeRegistry
    from notesmcp.config import Settings
    from notesmcp.security.agent_rate_limit import BroadcastLimiter
    from notesmcp.security.oauth import OAuthAddress
    from notesmcp.security.oauth_approvals import PendingApprovals
    from notesmcp.security.two_step import PendingSignIns
    from notesmcp.services.agents import SendRefusals

# Set by "do this later" on the setup page: / opens Today in that browser until a password is set.
SETUP_LATER_COOKIE = "nm_setup_later"


def _state(request: Any) -> Any:
    return request.app.state


def templates(request: Request) -> Any:
    """The Jinja environment wrapper (always set by ``create_app``)."""
    return _state(request).templates


def master_key(request: Request) -> MasterKey | None:
    """The resolved master key, or None when the app runs without one."""
    value: MasterKey | None = _state(request).get("master_key")
    return value


def set_master_key(request: Request, key: MasterKey) -> None:
    _state(request).master_key = key


def settings_store(request: Request) -> AppSettingsStore | None:
    """The access-control settings store (aggregator deployments only)."""
    value: AppSettingsStore | None = _state(request).get("app_settings_store")
    return value


# --- accessors that take the Veloce app itself (background tasks and websockets have no Request)


def service(app: Any) -> AggregatorService:
    """The ``AggregatorService`` the app was built with."""
    value: AggregatorService = app.state.service
    return value


def app_settings(app: Any) -> Settings:
    """The runtime ``Settings`` the app was built with."""
    value: Settings = app.state.settings
    return value


def access_settings_store(app: Any) -> AppSettingsStore | None:
    """The access-control settings store, or None outside aggregator deployments."""
    value: AppSettingsStore | None = app.state.get("app_settings_store")
    return value


def wake_registry(app: Any) -> WakeRegistry | None:
    """The agent long-poll registry, or None before ``create_app`` installs it."""
    value: WakeRegistry | None = app.state.get("wake_registry")
    return value


def mcp_sessions(app: Any) -> LiveMcpSessions:
    """The MCP session ids this server issued (always set by ``create_app``)."""
    value: LiveMcpSessions = app.state.mcp_sessions
    return value


def broadcast_limiter(app: Any) -> BroadcastLimiter:
    """Each sender's agent-broadcast budget (always set by ``create_app``)."""
    value: BroadcastLimiter = app.state.broadcast_limiter
    return value


def agent_send_refusals(app: Any) -> SendRefusals:
    """Agent sends refused since start, by error code (always set by ``create_app``)."""
    value: SendRefusals = app.state.agent_send_refusals
    return value


def agent_supervisor(app: Any) -> Supervisor | None:
    """The managed-agent supervisor; None outside ``--web`` (stdio never runs agents)."""
    value: Supervisor | None = app.state.get("agent_supervisor")
    return value


def pending_sign_ins(app: Any) -> PendingSignIns:
    """Sign-ins waiting for their two-step code (always set by ``create_app``)."""
    value: PendingSignIns = app.state.pending_sign_ins
    return value


def pending_approvals(app: Any) -> PendingApprovals:
    """Apps waiting for the owner's Allow (always set by ``create_app``)."""
    value: PendingApprovals = app.state.oauth_approvals
    return value


def oauth_address(app: Any) -> OAuthAddress | None:
    """Where apps sign in; None while this server has no public https address."""
    value: OAuthAddress | None = app.state.oauth_address
    return value


def palette(app: Any) -> str:
    """The palette pages are drawn in (the default, then the saved one from startup)."""
    value: str = app.state.palette
    return value


def set_palette(app: Any, value: str) -> None:
    app.state.palette = value


def phone_tabs(app: Any) -> list[str]:
    """The tabs on the phone bar (the default, then the saved ones from startup)."""
    value: list[str] = app.state.phone_tabs
    return value


def set_phone_tabs(app: Any, value: list[str]) -> None:
    app.state.phone_tabs = value


def pages_in_use(app: Any) -> list[str] | None:
    """Of review, agents and records, the pages the shell shows; None before the first look."""
    value: list[str] | None = app.state.get("pages_in_use")
    return value


def set_pages_in_use(app: Any, value: list[str]) -> None:
    app.state.pages_in_use = value


def bg_tasks(app: Any) -> set[asyncio.Task[Any]]:
    """Strong references to in-flight background tasks (so they are not garbage collected)."""
    value: set[asyncio.Task[Any]] = app.state.bg_tasks
    return value


def bg_semaphore(app: Any) -> asyncio.Semaphore:
    """The semaphore bounding concurrent background work."""
    value: asyncio.Semaphore = app.state.bg_semaphore
    return value


__all__ = [
    "app_settings",
    "bg_semaphore",
    "bg_tasks",
    "master_key",
    "service",
    "set_master_key",
    "settings_store",
    "templates",
    "wake_registry",
]
