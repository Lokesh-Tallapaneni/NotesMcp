"""Every size limit is defined once, used where it applies, written down, and enforced."""

from __future__ import annotations

from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.core import limits
from notesmcp.core import models as core_models
from notesmcp.services import attachments, project_updates, remote_media, webhooks
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

DOC = Path(__file__).resolve().parents[1] / "claudedocs" / "operations-safety.md"
H = {"X-Requested-With": "NotesMCP"}


def _limits() -> dict[str, int]:
    return {n: v for n, v in vars(limits).items() if n.startswith("MAX_") and isinstance(v, int)}


def test_the_modules_that_enforce_a_limit_use_the_central_value() -> None:
    from notesmcp.adapters.blob import base as blob_base

    assert core_models.MAX_TITLE_LEN == limits.MAX_TITLE_CHARS
    assert core_models.MAX_TAG_LEN == limits.MAX_TAG_CHARS
    assert core_models.MAX_BODY_LEN == limits.MAX_BODY_BYTES
    assert core_models.MAX_ASSIGNEE_LEN == limits.MAX_ASSIGNEE_CHARS
    assert messaging.MAX_BODY_BYTES == limits.MAX_MESSAGE_BYTES
    assert attachments.MAX_ATTACHMENT_BYTES == limits.MAX_ATTACHMENT_BYTES
    assert remote_media.MAX_IMAGE_BYTES == limits.MAX_REMOTE_IMAGE_BYTES
    assert project_updates.MAX_UPDATE_CHARS == limits.MAX_PROJECT_UPDATE_CHARS
    assert blob_base.MAX_BLOB_BYTES == limits.MAX_BLOB_BYTES
    assert webhooks.WEBHOOK_MAX_BODY_BYTES == limits.MAX_WEBHOOK_BODY_BYTES


@pytest.mark.parametrize(("name", "value"), sorted(_limits().items()))
def test_every_limit_is_written_down_with_its_value(name: str, value: int) -> None:
    rows = [line for line in DOC.read_text(encoding="utf-8").splitlines() if f"`{name}`" in line]
    assert rows, f"{name} is not in {DOC.name}"
    assert any(str(value) in row for row in rows), f"{name} = {value} is not in its row"


@pytest.fixture
def client() -> TestClient:
    import asyncio

    return TestClient(create_app(service=asyncio.run(_build_aggregator())))


def test_a_body_at_the_limit_is_accepted_and_one_byte_over_is_refused(client: TestClient) -> None:
    at_limit = "x" * limits.MAX_BODY_BYTES
    made = client.post("/api/v1/items", json={"title": "big", "body": at_limit}, headers=H)
    assert made.status_code == 200
    over = client.post("/api/v1/items", json={"title": "big", "body": at_limit + "x"}, headers=H)
    assert over.status_code == 422


def test_editing_a_body_past_the_limit_is_refused_too(client: TestClient) -> None:
    item_id = client.post("/api/v1/items", json={"title": "small"}, headers=H).json()["id"]
    over = client.patch(
        f"/api/v1/items/{item_id}", json={"body": "x" * (limits.MAX_BODY_BYTES + 1)}, headers=H
    )
    assert over.status_code == 422


def test_a_title_past_the_limit_is_refused(client: TestClient) -> None:
    over = client.post(
        "/api/v1/items", json={"title": "t" * (limits.MAX_TITLE_CHARS + 1)}, headers=H
    )
    assert over.status_code == 422
