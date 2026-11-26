"""``/api/v1/media``: remote images pass through this server, safely and only when allowed."""

from __future__ import annotations

import asyncio

import pytest
from veloce import TestClient

from notesmcp.core.errors import ValidationError
from notesmcp.services import remote_media
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def test_a_fetched_image_is_served_with_the_safe_headers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[str] = []

    async def fake(url: str, **_: object) -> tuple[bytes, str]:
        seen.append(url)
        return PNG, "image/png"

    monkeypatch.setattr(remote_media, "fetch_image", fake)
    response = client.get("/api/v1/media", params={"url": "https://img.example.com/a.png?x=1&y=2"})
    assert response.status_code == 200 and response.body == PNG
    assert seen == ["https://img.example.com/a.png?x=1&y=2"]
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "sandbox" in response.headers["content-security-policy"]


def test_an_unsafe_address_is_a_422_not_a_fetch(client: TestClient) -> None:
    response = client.get("/api/v1/media", params={"url": "http://169.254.169.254/latest/"})
    assert response.status_code == 422, response.text


def test_the_address_is_required(client: TestClient) -> None:
    assert client.get("/api/v1/media").status_code == 422


def test_it_can_be_turned_off(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = asyncio.run(_build_aggregator())
    object.__setattr__(svc.settings, "remote_images", False)
    called = False

    async def fake(url: str, **_: object) -> tuple[bytes, str]:
        nonlocal called
        called = True
        return PNG, "image/png"

    monkeypatch.setattr(remote_media, "fetch_image", fake)
    response = TestClient(create_app(service=svc)).get(
        "/api/v1/media", params={"url": "https://img.example.com/a.png"}
    )
    assert response.status_code == 404 and not called


def test_a_validation_error_from_the_guard_names_the_field(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake(url: str, **_: object) -> tuple[bytes, str]:
        raise ValidationError(field="url", reason="that address is not a public web server")

    monkeypatch.setattr(remote_media, "fetch_image", fake)
    response = client.get("/api/v1/media", params={"url": "https://x.example.com/a.png"})
    assert response.status_code == 422 and response.json()["details"]["field"] == "url"
