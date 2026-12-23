"""Every size limit is defined once, used where it applies, written down, and enforced."""

from __future__ import annotations

from pathlib import Path

import pytest
from veloce import TestClient

from notesmcp.agents import messaging
from notesmcp.aggregator import bulk
from notesmcp.core import limits
from notesmcp.core import models as core_models
from notesmcp.services import (
    attachments,
    inbound_webhooks,
    inbox,
    pagination,
    project_updates,
    record_history,
    record_types,
    remote_media,
    saved_views,
)
from notesmcp.web.api import archive
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

DOC = Path(__file__).resolve().parents[1] / "deploy" / "operations-safety.md"
H = {"X-Requested-With": "NotesMCP"}


def _limits() -> dict[str, int]:
    return {
        n: v
        for n, v in vars(limits).items()
        if n.startswith(("MAX_", "DEFAULT_")) and isinstance(v, int)
    }


def test_the_modules_that_enforce_a_limit_use_the_central_value() -> None:
    assert core_models.MAX_TITLE_LEN == limits.MAX_TITLE_CHARS
    assert core_models.MAX_TAG_LEN == limits.MAX_TAG_CHARS
    assert core_models.MAX_BODY_LEN == limits.MAX_BODY_BYTES
    assert core_models.MAX_ASSIGNEE_LEN == limits.MAX_ASSIGNEE_CHARS
    assert messaging.MAX_BODY_BYTES == limits.MAX_MESSAGE_BYTES
    assert attachments.MAX_ATTACHMENT_BYTES == limits.MAX_ATTACHMENT_BYTES
    assert remote_media.MAX_IMAGE_BYTES == limits.MAX_REMOTE_IMAGE_BYTES
    assert project_updates.MAX_UPDATE_CHARS == limits.MAX_PROJECT_UPDATE_CHARS
    assert inbound_webhooks.WEBHOOK_MAX_BODY_BYTES == limits.MAX_WEBHOOK_BODY_BYTES
    assert core_models.MAX_TAGS_PER_CALL == limits.MAX_TAGS_PER_CALL
    assert (pagination.DEFAULT_LIMIT, pagination.MAX_LIMIT) == (
        limits.DEFAULT_PAGE_SIZE,
        limits.MAX_PAGE_SIZE,
    )
    assert (messaging.DEFAULT_LIST_LIMIT, messaging.MAX_LIST_LIMIT) == (
        limits.DEFAULT_MESSAGE_PAGE,
        limits.MAX_MESSAGE_PAGE,
    )
    assert messaging.MAX_UNACKED_PER_PAIR == limits.MAX_UNACKED_PER_PAIR
    assert bulk.MAX_BULK_LIMIT == limits.MAX_BULK_IDS
    assert archive.MAX_PURGE_IDS == limits.MAX_PURGE_IDS
    assert (inbox.MAX_REVIEW_ROWS, inbox.MAX_FEED_ROWS) == (
        limits.MAX_REVIEW_ROWS,
        limits.MAX_FEED_ROWS,
    )
    assert (saved_views.MAX_VIEWS, saved_views.MAX_NAME) == (
        limits.MAX_SAVED_VIEWS,
        limits.MAX_SAVED_VIEW_NAME_CHARS,
    )
    assert record_types.MAX_TYPE_NAME_CHARS == limits.MAX_RECORD_TYPE_NAME_CHARS
    assert (record_history.MAX_PAGE, record_history.MAX_FAILURES) == (
        limits.MAX_RECORD_HISTORY_PAGE,
        limits.MAX_RECORD_FAILURES,
    )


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
    assert made.status_code == 201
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
