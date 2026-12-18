"""JSON API, one module per domain, each mounted once under its prefix.

Every public module in this package is a domain and is found by scanning, so adding one is
creating the file. Modules declare paths relative to the prefix: ``routers`` (default: the
module's ``router``) are the public API under ``API_PREFIX``, and routes marked
``expose_as_mcp_tool=True`` are also MCP tools; ``ui_routers`` are the page read models under
``UI_PREFIX``, read only by the web pages and the Android app; ``root_routers`` mount at ``/``
(inbound webhooks, whose URLs providers already hold, and the desktop app's own controls, which
carry their own token).

Path scheme (``tests/web/test_route_layout.py`` holds new routes to it):

- Collections are plural kebab nouns. A read is ``GET`` on the collection with filters; a read
  that needs a body is ``POST /<collection>/query``, never a bare ``POST`` on a noun.
- A command on one resource is ``POST /<collection>/{id}/<verb>`` (``archive``, ``restore``,
  ``duplicate``, ``accept``); on many it is ``POST /<collection>/bulk``.
- A sub-domain nests under its owner (``/items/{id}/comments``, ``/record-types/{id}/versions``).
- Page read models live only under ``UI_PREFIX``.
- Handler names are ``verb_noun``. A handler name is also its MCP tool and the action a key's
  fence stores, so an existing name changes only with a migration of the stored key actions.
"""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

from veloce import APIRouter

from notesmcp.core.paths import API_PREFIX, UI_PREFIX

_MOUNTS = (("routers", API_PREFIX), ("ui_routers", UI_PREFIX), ("root_routers", ""))


def _domains() -> tuple[ModuleType, ...]:
    names = sorted(m.name for m in pkgutil.iter_modules(__path__) if not m.name.startswith("_"))
    return tuple(importlib.import_module(f"{__name__}.{name}") for name in names)


def _routers(module: ModuleType) -> list[tuple[APIRouter, str]]:
    """``routers`` defaults to the module's ``router`` unless it mounts that at the root."""
    own = getattr(module, "routers", None)
    if own is None and not hasattr(module, "root_routers"):
        if not hasattr(module, "router"):
            raise ImportError(f"{module.__name__} declares no router to mount")
        own = (module.router,)
    mounts = {"routers": own or (), "ui_routers": getattr(module, "ui_routers", ())}
    mounts["root_routers"] = getattr(module, "root_routers", ())
    return [(r, prefix) for attr, prefix in _MOUNTS for r in mounts[attr]]


DOMAINS = _domains()

router = APIRouter()
for _module in DOMAINS:
    for _router, _prefix in _routers(_module):
        router.include_router(_router, prefix=_prefix)

__all__ = ["API_PREFIX", "DOMAINS", "UI_PREFIX", "router"]
