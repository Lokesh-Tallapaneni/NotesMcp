"""``update_config_toml`` changes single settings and keeps everything else the user wrote."""

from __future__ import annotations

import stat
import sys
from pathlib import Path

import pytest

from notesmcp.config import Settings
from notesmcp.config_file import update_config_toml
from notesmcp.core.errors import ConfigError

WRITTEN = """\
# my notes server
web_port = 8765  # the usual one
log_level = "DEBUG"

[hooks]
wikilinks = false
"""


def test_a_change_keeps_comments_other_keys_and_tables(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(WRITTEN, encoding="utf-8")
    update_config_toml({"web_port": 8770, "web_host": "0.0.0.0"}, path=path)
    text = path.read_text(encoding="utf-8")
    assert "# my notes server" in text and "# the usual one" in text
    assert "web_port = 8770" in text and 'web_host = "0.0.0.0"' in text
    assert 'log_level = "DEBUG"' in text and "[hooks]\nwikilinks = false" in text
    assert text.index("web_host") < text.index("[hooks]"), "a new key never lands in a table"


def test_none_removes_a_key(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(WRITTEN, encoding="utf-8")
    update_config_toml({"log_level": None, "never_set": None}, path=path)
    assert "log_level" not in path.read_text(encoding="utf-8")


def test_a_missing_file_and_folder_are_created(tmp_path: Path) -> None:
    path = tmp_path / "new" / "config.toml"
    assert update_config_toml({"web_port": 9001}, path=path) == path
    assert path.read_text(encoding="utf-8").strip() == "web_port = 9001"


def test_the_written_file_is_what_settings_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_toml: None
) -> None:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path))
    update_config_toml({"web_port": 8799, "web_host": "0.0.0.0"})
    settings = Settings()
    assert (settings.web_port, settings.web_host) == (8799, "0.0.0.0")


def test_a_file_that_is_not_toml_is_refused_and_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("web_port = = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"config\.toml"):
        update_config_toml({"web_port": 8770}, path=path)
    assert path.read_text(encoding="utf-8") == "web_port = = 1\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX file modes")
@pytest.mark.parametrize("before", [None, 0o600, 0o644])
def test_the_written_file_is_its_owners_alone(tmp_path: Path, before: int | None) -> None:
    # It may hold a provider's token; a Settings save must never widen it again.
    path = tmp_path / "config.toml"
    if before is not None:
        path.write_text(WRITTEN, encoding="utf-8")
        path.chmod(before)
    update_config_toml({"access_mode": "home"}, path=path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not path.with_name("config.toml.tmp").exists()
