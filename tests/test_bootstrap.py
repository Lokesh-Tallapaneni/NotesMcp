from pathlib import Path

import pytest

from notesmcp.bootstrap import build_service
from notesmcp.config import Settings


def test_build_service_with_sqlite(tmp_path: Path) -> None:
    s = Settings(sqlite_path=tmp_path / "notes.db")
    svc = build_service(s)
    # smoke-add an item
    item = svc.add_item(title="hi")
    assert item.title == "hi"


def test_unknown_backend_raises(tmp_path: Path) -> None:
    s = Settings(sqlite_path=tmp_path / "notes.db")
    object.__setattr__(s, "storage_backend", "unknown")  # bypass Literal at runtime
    from notesmcp.core.errors import ConfigError

    with pytest.raises(ConfigError):
        build_service(s)
