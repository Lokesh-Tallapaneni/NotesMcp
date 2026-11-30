"""Aggregator review, contract findings K1 to K6: each claim reproduced, or pinned with a guard.

See claudedocs/aggregator-review.md for what each test showed on the code as it was.
"""

from __future__ import annotations

import inspect

import pytest

from notesmcp.aggregator import writes
from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.aggregator.provider import WebhookAcceptingSource
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.sources._registry import all_sources
from notesmcp.sources.base import BaseSource
from tests.web.conftest import _build_aggregator


class _OneOpSource(BaseSource):
    name = "fake"

    async def add_comment(self, *, external_id: str, external_url: str | None, body: str) -> None:
        self.seen = body


def _remote_row() -> dict[str, object]:
    return {"id": "i1", "source": "fake", "external_id": "x1", "external_url": None}


async def test_k1_a_misspelled_write_op_is_a_loud_error_not_a_read_only_source() -> None:
    svc = await _build_aggregator()
    svc._writes._sources["fake"] = _OneOpSource()  # type: ignore[assignment]
    with pytest.raises(ValueError, match="add_coment"):
        await svc._writes._remote_write(_remote_row(), op="add_coment", body="hi")


async def test_k1_an_op_the_source_does_not_implement_is_still_read_only() -> None:
    svc = await _build_aggregator()
    svc._writes._sources["fake"] = _OneOpSource()  # type: ignore[assignment]
    with pytest.raises(ReadOnlyError):
        await svc._writes._remote_write(_remote_row(), op="set_due", due_at=None)


def test_k1_the_unconfigured_stub_has_every_remote_write_op() -> None:
    missing = [op for op in writes.REMOTE_OPS if not hasattr(UnconfiguredSource, op)]
    assert missing == []


def test_k2_every_registered_source_has_the_hooks_the_aggregator_probes_for() -> None:
    for entry in all_sources():
        cls = entry.cls
        assert issubclass(cls, BaseSource), entry.name
        for hook in ("note_sync_failure", "restore_sync_state", "handle_webhook"):
            assert callable(getattr(cls, hook, None)), (entry.name, hook)


def test_k4_every_registered_source_accepts_the_webhook_protocol() -> None:
    """So the isinstance branch in handle_webhook_for only guards non-BaseSource providers."""
    for entry in all_sources():
        assert hasattr(entry.cls, "handle_webhook"), entry.name
    assert not isinstance(object(), WebhookAcceptingSource)


async def test_k4_a_provider_without_a_webhook_method_is_rejected_not_crashed() -> None:
    svc = await _build_aggregator()

    class _NoWebhook:
        name = "plain"

    svc._sync._sources["plain"] = _NoWebhook()  # type: ignore[assignment]
    result = await svc.handle_webhook_for("plain", headers={}, body=b"")
    assert result["accepted"] is False and "does not support webhooks" in result["detail"]


def test_k5_every_logged_op_is_a_real_write_method() -> None:
    methods = {n for n, _ in inspect.getmembers(writes.WritesCollaborator)}
    assert sorted(writes._LOGGED_OPS - methods) == []
    assert sorted(set(writes._ITEM_ARG) - writes._LOGGED_OPS) == []
    assert sorted(writes._NO_DIFF_OPS - writes._LOGGED_OPS) == []


# A public write method that changes no item, so it is not in the item change log.
_NOT_ITEM_CHANGES = frozenset(
    {
        "accept_change", "revert_change", "archive_project", "unarchive_project", "create_project",
        "rename_project", "move_project", "create_tag", "manage_tag", "duplicate_item",
        "refresh_wikilinks", "check_parent", "get_project", "list_links", "wikilink_warnings",
    }
)  # fmt: skip


def test_k5_a_new_public_write_method_must_be_logged_or_listed_as_not_an_item_change() -> None:
    public = {
        n
        for n, f in inspect.getmembers(writes.WritesCollaborator, inspect.iscoroutinefunction)
        if not n.startswith("_")
    }
    assert sorted(public - writes._LOGGED_OPS - _NOT_ITEM_CHANGES) == []


# Sources that never report a rate limit, so they need no floor setting.
_NO_RATE_LIMIT = frozenset({"local", "dropbox", "s3", "gdrive"})


def test_k6_a_registered_source_either_has_a_rate_limit_floor_setting_or_is_listed_as_exempt() -> (
    None
):
    lacking = {
        e.name for e in all_sources() if f"{e.name}_ratelimit_floor" not in Settings.model_fields
    }
    assert lacking == _NO_RATE_LIMIT


def test_k6_the_floor_is_read_through_one_named_lookup() -> None:
    settings = Settings()
    assert settings.ratelimit_floor("github") == settings.github_ratelimit_floor
    assert settings.ratelimit_floor("dropbox") == 0


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "2026-01-01",
        "2026-01-01T10:00:00",
        "2026-01-01T10:00:00Z",
        "2026-01-01T10:00:00+05:30",
    ],
)
def test_c3_parse_time_and_iso_to_dt_agree(value: str | None) -> None:
    from notesmcp.aggregator._row import iso_to_dt
    from notesmcp.services._shared import parse_time

    assert parse_time(value) == iso_to_dt(value)


def test_c3_there_is_one_function_that_closes_a_source() -> None:
    from notesmcp.aggregator import service, sync

    assert service.safe_close is sync.safe_close
