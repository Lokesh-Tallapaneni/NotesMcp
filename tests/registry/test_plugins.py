"""Third-party provider packages (P3-1): found through entry points, only when switched on."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from notesmcp import entrypoint
from notesmcp.core.errors import ConfigError
from notesmcp.registry import discovery, lookup
from notesmcp.registry.lookup import validate_registry
from tests.registry.fake_provider.spec import ACME_SPEC

GROUP = "notesmcp.test_providers"


def _install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module_body: str, group: str = GROUP
) -> None:
    """A distribution on ``sys.path`` whose entry point names ``acme_plugin``."""
    (tmp_path / "acme_plugin.py").write_text(module_body, encoding="utf-8")
    info = tmp_path / "acme_plugin-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: acme-plugin\nVersion: 1.0\n", encoding="utf-8"
    )
    (info / "entry_points.txt").write_text(f"[{group}]\nacme = acme_plugin\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "acme_plugin", raising=False)


def test_plugins_are_off_unless_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(discovery.PLUGINS_ENV, raising=False)
    assert discovery.plugins_enabled() is False
    monkeypatch.setenv(discovery.PLUGINS_ENV, "yes")
    assert discovery.plugins_enabled() is True


def test_an_installed_package_adds_its_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path,
        monkeypatch,
        "from tests.registry.fake_provider.spec import ACME_SPEC as SPEC\n",
    )
    assert discovery.plugin_specs(GROUP) == (ACME_SPEC,)
    validate_registry(discovery.discover() + discovery.plugin_specs(GROUP))


def test_a_plugin_cannot_take_a_built_in_short_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = lookup.get("github").display.short_code
    _install(
        tmp_path,
        monkeypatch,
        "from dataclasses import replace\n"
        "from tests.registry.fake_provider.spec import ACME_SPEC\n"
        "from notesmcp.registry.spec import Display\n"
        f"SPEC = replace(ACME_SPEC, display=Display(short_code={taken!r}))\n",
    )
    with pytest.raises(ConfigError, match="is used by both"):
        validate_registry(discovery.discover() + discovery.plugin_specs(GROUP))


def test_a_plugin_that_fails_to_load_stops_startup_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(tmp_path, monkeypatch, "raise RuntimeError('broken install')\n")
    with pytest.raises(ConfigError, match=r"'acme'.*broken install"):
        discovery.plugin_specs(GROUP)


def test_a_plugin_module_must_declare_a_spec(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(tmp_path, monkeypatch, "VALUE = 1\n")
    with pytest.raises(ConfigError, match="SPEC or SPECS"):
        discovery.plugin_specs(GROUP)


def test_importing_the_entry_point_loads_no_plugin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path, monkeypatch, "raise RuntimeError('broken install')\n", discovery.PLUGIN_GROUP
    )
    env = {
        **os.environ,
        discovery.PLUGINS_ENV: "1",
        "PYTHONPATH": os.pathsep.join([str(tmp_path), *sys.path]),
    }
    done = subprocess.run(
        [sys.executable, "-c", "import notesmcp.entrypoint"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr


def test_a_plugin_that_fails_to_load_stops_main_with_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path, monkeypatch, "raise RuntimeError('broken install')\n", discovery.PLUGIN_GROUP
    )
    monkeypatch.setenv(discovery.PLUGINS_ENV, "1")
    monkeypatch.setattr(entrypoint, "_run_doctor", lambda: pytest.fail("the doctor ran"))
    with pytest.raises(SystemExit, match=r"^error: provider plugin 'acme'.*broken install$"):
        entrypoint.main(["--doctor"])


def test_load_without_plugins_ignores_the_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(
        tmp_path, monkeypatch, "raise RuntimeError('broken install')\n", discovery.PLUGIN_GROUP
    )
    monkeypatch.setenv(discovery.PLUGINS_ENV, "1")
    lookup.load(plugins=False)
    assert "local" in lookup.names()


def test_an_extended_registry_is_restored_after_the_block() -> None:
    before = lookup.names()
    with lookup.extended(ACME_SPEC):
        assert lookup.get("acme") is ACME_SPEC
    assert lookup.names() == before
    assert not lookup.is_registered("acme")
