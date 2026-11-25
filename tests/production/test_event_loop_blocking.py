"""CPU-heavy work in a request must run off the event loop, or other API calls wait behind it."""

from __future__ import annotations

import asyncio
import base64
import tempfile
import threading
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.aggregator import writes as writes_module
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

HEADERS = {"X-Requested-With": "NotesMCP"}


@pytest.fixture
def client() -> TestClient:
    svc = asyncio.run(_build_aggregator())
    svc.settings.attachments_path = Path(tempfile.mkdtemp()) / "files"
    return TestClient(create_app(service=svc))


def test_editing_a_note_parses_its_body_off_the_loop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop_thread = threading.get_ident()
    seen: list[int] = []
    real = writes_module.extract_wikilink_titles

    def spy(text: str) -> list[str]:
        seen.append(threading.get_ident())
        return real(text)

    monkeypatch.setattr(writes_module, "extract_wikilink_titles", spy)
    note = client.post("/api/v1/items", json={"title": "Big note"}, headers=HEADERS).json()["id"]
    body = "see [[Big note]] and more text\n" * 2000
    done = client.patch(f"/api/v1/items/{note}", json={"body": body}, headers=HEADERS)
    assert done.status_code == 200
    assert seen, "the wikilink parser was never called"
    assert loop_thread not in seen, "the markdown parse ran on the event loop"


def test_an_upload_decodes_its_base64_off_the_loop(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop_thread = threading.get_ident()
    big_calls: list[int] = []
    real = base64.b64decode

    def spy(data: Any, *args: Any, **kwargs: Any) -> bytes:
        if len(data) > 100_000:
            big_calls.append(threading.get_ident())
        return real(data, *args, **kwargs)

    monkeypatch.setattr(base64, "b64decode", spy)
    item = client.post("/api/v1/items", json={"title": "Files"}, headers=HEADERS).json()["id"]
    pdf = b"%PDF-1.7\n" + b"\x00" * 600_000
    body = {"file_name": "big.pdf", "content_base64": base64.b64encode(pdf).decode()}
    made = client.post(f"/api/v1/items/{item}/attachments", json=body, headers=HEADERS)
    assert made.status_code == 200
    assert big_calls, "the upload was never decoded"
    assert loop_thread not in big_calls, "the base64 decode ran on the event loop"


def test_the_watchdog_is_off_unless_asked_for() -> None:
    svc = asyncio.run(_build_aggregator())
    assert create_app(service=svc).config.get("EVENT_LOOP_WATCHDOG") in (None, False)


def test_the_watchdog_turns_on_from_the_setting() -> None:
    from notesmcp.config import Settings

    svc = asyncio.run(_build_aggregator())
    on = create_app(service=svc, settings=Settings(event_loop_watchdog=True))
    assert on.config["EVENT_LOOP_WATCHDOG"] is True


async def test_opening_a_source_client_builds_its_http_client_off_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx
    import respx

    from notesmcp.adapters.todoist import TodoistAdapter

    loop_thread = threading.get_ident()
    built_on: list[int] = []
    real = httpx.AsyncClient

    def spy(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        built_on.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    probe = {"sync_token": "t", "full_sync": True, "items": [], "projects": [], "labels": []}
    with respx.mock(base_url="https://api.todoist.com") as mock:
        mock.post("/api/v1/sync").mock(return_value=httpx.Response(200, json=probe))
        adapter = TodoistAdapter(token="t1", cache_path=tmp_path / "td.db")
        await adapter.open()
        await adapter.close()
    assert built_on, "no HTTP client was built"
    assert loop_thread not in built_on, "the HTTP client was built on the event loop"
