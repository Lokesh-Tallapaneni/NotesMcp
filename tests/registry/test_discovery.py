"""Discovery finds every provider folder's spec, in display order (M2 step 3).

Until each built-in moves into its own folder, ``BUILTINS`` and discovery are compared: whatever
discovery finds must be the very spec ``BUILTINS`` lists, so each move keeps the registry equal.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.registry.builtins import BUILTINS
from notesmcp.registry.discovery import discover

_SPEC = """
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.registry import Display, ProviderSpec, SyncPolicy


def _load():
    raise AssertionError("discovery must not load the provider class")


def make(name, code, order=1000):
    return ProviderSpec(
        name=name,
        title=name.title(),
        display=Display(short_code=code),
        credentials=CredentialSchema(source=name, title=name.title(), fields=()),
        load_source=_load,
        sync=SyncPolicy(stale_secs=60, ratelimit_floor=0),
        order=order,
    )
"""


def _package(root: Path, name: str, folders: dict[str, str | None]) -> str:
    """A provider package under ``root``: folder name to its spec.py body (None: no spec)."""
    base = root / name
    base.mkdir()
    (base / "__init__.py").write_text("")
    (base / "_specs.py").write_text(_SPEC)
    for folder, body in folders.items():
        (base / folder).mkdir()
        (base / folder / "__init__.py").write_text("")
        if body is not None:
            spec = f"from {name}._specs import make\n" + textwrap.dedent(body)
            (base / folder / "spec.py").write_text(spec)
    return name


def test_the_builtins_are_listed_in_display_order() -> None:
    assert tuple(sorted(BUILTINS, key=lambda s: (s.order, s.name))) == BUILTINS
    assert BUILTINS[0].name == "local"


def test_every_discovered_provider_is_the_spec_the_builtins_list() -> None:
    builtins = {spec.name: spec for spec in BUILTINS}
    found = discover()
    assert all(builtins.get(spec.name) is spec for spec in found)
    assert [s.name for s in found] == [s.name for s in BUILTINS if s in found]


def test_discovery_reads_spec_and_specs_and_sorts_by_order_then_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    package = _package(
        tmp_path,
        "disc_ok",
        {
            "zeta": "SPEC = make('zeta', 'ZE', order=5)\n",
            "family": "SPECS = (make('beta', 'BE'), make('alpha', 'AL'))\n",
            "nospec": None,
            "_private": "SPEC = make('hidden', 'HI', order=0)\n",
        },
    )
    assert [s.name for s in discover(package)] == ["zeta", "alpha", "beta"]


def test_a_spec_module_that_declares_nothing_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    package = _package(tmp_path, "disc_empty", {"empty": "VALUE = 1\n"})
    with pytest.raises(ConfigError, match="must declare SPEC or SPECS"):
        discover(package)


def test_a_broken_import_inside_a_spec_is_not_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    package = _package(tmp_path, "disc_broken", {"bad": "import not_a_real_module_xyz\n"})
    with pytest.raises(ModuleNotFoundError, match="not_a_real_module_xyz"):
        discover(package)
