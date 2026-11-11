"""Typed access to what ``create_app`` stores on ``app.state``.

Veloce's ``app.state`` is an untyped dict. Everything the web layer reads from it goes through
these functions, so the keys and their types live in one place and handlers never call
``getattr(request.app.state, ...)`` with a string.
"""

from __future__ import annotations

from typing import Any

from veloce import Request

from notesmcp.credentials.master_key import MasterKey
from notesmcp.security.settings_store import AppSettingsStore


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


__all__ = ["master_key", "set_master_key", "settings_store", "templates"]
