"""The deployment files name API paths that exist (a stale path is a silent 404 in production)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from veloce import TestClient

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"
FILES = ("smoke.sh", "nginx.conf.example", "Caddyfile")
_API_PATH = re.compile(r"/api/[A-Za-z0-9/_.-]*[A-Za-z0-9_-]")


def _paths() -> list[str]:
    found: set[str] = set()
    for name in FILES:
        found.update(_API_PATH.findall((DEPLOY / name).read_text(encoding="utf-8")))
    return sorted(found)


def test_the_deploy_files_name_api_paths() -> None:
    assert "/api/v1/events" in _paths()


@pytest.mark.parametrize("path", _paths())
def test_every_api_path_in_the_deploy_files_exists(
    client: TestClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.web.api import events

    # Loopback is keyless here, so the gate lets the request reach routing; 405 means the route
    # exists with another method. A full subscriber table makes the event stream answer at once.
    monkeypatch.setattr(events, "MAX_SSE_SUBSCRIBERS", 0)
    assert client.get(path).status_code != 404, path


@pytest.mark.parametrize("stale", ["/api/events", "/api/sources", "/api/messages/receive"])
def test_a_path_from_before_the_v1_move_is_a_404(client: TestClient, stale: str) -> None:
    assert client.get(stale).status_code == 404
