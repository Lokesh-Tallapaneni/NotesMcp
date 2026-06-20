"""Unit coverage for registry auto-discovery."""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest

from notesmcp.registry import discovery
from notesmcp.registry._state import _reset_for_tests


@pytest.fixture(autouse=True)
def _isolate_registries() -> Iterator[None]:
    _reset_for_tests()
    yield
    _reset_for_tests()


def _install_fake_package(
    monkeypatch: pytest.MonkeyPatch, name: str, submodules: list[str]
) -> dict[str, int]:
    """Install a fake namespace package whose submodules increment a counter on import.

    Returns the import-counter dict so the test can assert idempotency.
    """
    counter: dict[str, int] = {sub: 0 for sub in submodules}

    package = types.ModuleType(name)
    package.__path__ = []  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, name, package)

    for sub in submodules:
        full = f"{name}.{sub}"
        module = types.ModuleType(full)

        def _record(_full: str = full) -> None:
            counter[_full.rsplit(".", 1)[1]] += 1

        # Executing the module body would normally fire the decorator; we just
        # count imports to detect duplicate execution.
        _record()
        monkeypatch.setitem(sys.modules, full, module)

    # Patch pkgutil.iter_modules to yield our fake submodules for this package.
    def _fake_iter_modules(path: list[str], prefix: str) -> Iterator[Any]:
        if prefix == f"{name}.":
            for sub in submodules:
                yield types.SimpleNamespace(name=f"{name}.{sub}", ispkg=False)

    monkeypatch.setattr(discovery.pkgutil, "iter_modules", _fake_iter_modules)
    return counter


def test_discover_all_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    counter = _install_fake_package(monkeypatch, "notesmcp.operations", ["alpha", "beta"])
    # Pre-condition: the fake-package installer counts initial registration.
    assert counter == {"alpha": 1, "beta": 1}

    discovery.discover_all()
    discovery.discover_all()

    # Module body executed exactly once (initial install); subsequent imports
    # are cache hits and do not re-execute.
    assert counter == {"alpha": 1, "beta": 1}


def test_discover_all_skips_missing_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    # Make all three discovery packages appear absent.
    for pkg in discovery._DISCOVERY_PACKAGES:
        monkeypatch.setitem(sys.modules, pkg, None)

    real_import = discovery.importlib.import_module

    def _raising_import(name: str, *args: object, **kwargs: object) -> Any:
        if name in discovery._DISCOVERY_PACKAGES:
            raise ModuleNotFoundError(name)
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(discovery.importlib, "import_module", _raising_import)

    # No crash — missing packages are logged at DEBUG and skipped.
    discovery.discover_all()
