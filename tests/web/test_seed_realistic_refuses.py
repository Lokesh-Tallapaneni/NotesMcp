"""The realistic seed refuses a server that already has items instead of stopping half way (COORD-T1)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import seed_realistic  # noqa: E402


def test_a_server_that_already_has_items_is_refused_before_any_write(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    writes: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/api/v1/queries/stats":
            return httpx.Response(200, json={"total": 306})
        writes.append(f"{request.method} {request.url.path}")
        return httpx.Response(409, json={"code": "conflict"})

    real_client = httpx.Client

    def client(**kwargs: Any) -> httpx.Client:
        return real_client(transport=httpx.MockTransport(answer), **kwargs)

    monkeypatch.setattr(seed_realistic.httpx, "Client", client)
    assert seed_realistic.main(["--base-url", "http://seed.test"]) == 2
    assert writes == []
    assert "already holds 306 items" in capsys.readouterr().err
