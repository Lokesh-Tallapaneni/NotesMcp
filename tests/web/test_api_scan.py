"""Every public module in ``web/api`` is mounted by the scan, with no hand-kept list (P2-20)."""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

import pytest
from veloce import APIRouter

from notesmcp.core.paths import API_PREFIX, UI_PREFIX
from notesmcp.web import api

API_DIR = Path(api.__file__).parent


def test_every_public_module_is_a_mounted_domain() -> None:
    on_disk = sorted(p.stem for p in API_DIR.glob("*.py") if not p.stem.startswith("_"))
    assert [m.__name__.rsplit(".", 1)[1] for m in api.DOMAINS] == on_disk


def _module(**attrs: object) -> ModuleType:
    module = ModuleType("notesmcp.web.api.example")
    module.__dict__.update(attrs)
    return module


def test_a_module_mounts_its_router_under_the_api_prefix_by_default() -> None:
    router, ui = APIRouter(), APIRouter()
    assert api._routers(_module(router=router, ui_routers=(ui,))) == [
        (router, API_PREFIX),
        (ui, UI_PREFIX),
    ]


def test_a_root_router_is_not_also_mounted_under_the_api_prefix() -> None:
    router = APIRouter()
    assert api._routers(_module(router=router, root_routers=(router,))) == [(router, "")]


def test_a_module_with_nothing_to_mount_fails_loudly() -> None:
    with pytest.raises(ImportError, match="declares no router"):
        api._routers(_module())
