"""Direct tests for the services extracted from the heaviest handlers."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.services import item_queries, item_updates, settings, webhooks
from notesmcp.services.guards import NotAggregatorError, UnknownSourceError
from tests.web.conftest import _build_aggregator


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _find(agg: AggregatorService, **overrides: object):
    args: dict[str, object] = {
        "project_id": None,
        "tag_ids": None,
        "is_task": None,
        "done": None,
        "due_before": None,
        "due_after": None,
        "include_snoozed": False,
        "include_archived": False,
        "ready_only": False,
        "limit": 100,
        "offset": 0,
        "order_by": "updated",
        "order": "desc",
        "source": None,
        "cursor": None,
        "no_project": False,
        "assigned_to_me": None,
        "updated_before": None,
        "created_after": None,
        "done_after": None,
        "has_due": None,
    }
    args.update(overrides)
    return item_queries.find_items_page(agg, **args)  # type: ignore[arg-type]


# ---------------------------------------------------------------- item paging


async def test_paging_walks_every_item_once_with_a_cursor(agg: AggregatorService) -> None:
    for n in range(5):
        await agg.add_item(title=f"Item {n}", is_task=True)
    seen: list[str] = []
    cursor = None
    for _ in range(5):
        page = await _find(agg, limit=2, cursor=cursor)
        seen += [i.title for i in page.items]
        if not page.has_more:
            break
        assert page.next_cursor is not None
        cursor = page.next_cursor
    assert sorted(seen) == [f"Item {n}" for n in range(5)]


async def test_offset_paging_reports_the_next_offset(agg: AggregatorService) -> None:
    for n in range(3):
        await agg.add_item(title=f"I{n}", is_task=True)
    page = await _find(agg, limit=2)
    assert page.has_more and page.next_offset == 2 and len(page.items) == 2
    last = await _find(agg, limit=2, offset=2)
    assert not last.has_more and last.next_offset is None and last.next_cursor is None


@pytest.mark.parametrize(
    "overrides",
    [{"order_by": "colour"}, {"order": "sideways"}, {"due_before": "not a date at all zzz"}],
)
async def test_paging_rejects_bad_ordering_and_dates(
    agg: AggregatorService, overrides: dict[str, object]
) -> None:
    with pytest.raises((ValidationError, ValueError)):
        await _find(agg, **overrides)


def test_a_valid_ordering_is_accepted() -> None:
    assert item_queries.validate_order("due", "asc") == ("due", "asc")


# ---------------------------------------------------------------- item edits


async def _edit(agg: AggregatorService, item_id: str, **fields: object):
    base: dict[str, object] = {
        "title": None,
        "body": None,
        "is_task": None,
        "due": None,
        "project_id": None,
        "parent_id": None,
        "add_tags": None,
        "remove_tags": None,
        "clear_due": False,
        "clear_project": False,
        "expected_updated_at": None,
    }
    base.update(fields)
    return await item_updates.update_item_fields(agg, item_id, **base)  # type: ignore[arg-type]


async def test_edits_apply_every_supplied_field_in_one_call(agg: AggregatorService) -> None:
    project = await agg.create_project("P")
    item = await agg.add_item(title="Old", is_task=True)
    updated = await _edit(
        agg,
        str(item.id),
        title="New",
        body="text",
        due="2031-05-06",
        project_id=str(project.id),
        add_tags=["urgent"],
    )
    assert updated.title == "New" and updated.body == "text"
    assert updated.due_at is not None and updated.due_at.year == 2031
    assert str(updated.project_id) == str(project.id) and updated.tag_ids


async def test_empty_strings_clear_due_and_project(agg: AggregatorService) -> None:
    project = await agg.create_project("P")
    item = await agg.add_item(title="T", is_task=True)
    await _edit(agg, str(item.id), due="2031-05-06", project_id=str(project.id))
    cleared = await _edit(agg, str(item.id), due="", project_id="")
    assert cleared.due_at is None and cleared.project_id is None


async def test_a_bad_date_changes_nothing(agg: AggregatorService) -> None:
    item = await agg.add_item(title="Keep", is_task=True)
    with pytest.raises(ValidationError):
        await _edit(agg, str(item.id), title="Changed", due="blorp the day after")
    assert (await agg.get_item(item.id)).item.title == "Keep"


async def test_a_stale_expected_timestamp_is_a_conflict_and_changes_nothing(
    agg: AggregatorService,
) -> None:
    item = await agg.add_item(title="Keep", is_task=True)
    with pytest.raises(ConflictError):
        await _edit(
            agg, str(item.id), title="Changed", expected_updated_at="2001-01-01T00:00:00+00:00"
        )
    assert (await agg.get_item(item.id)).item.title == "Keep"


@pytest.mark.parametrize("value", ["yesterday-ish", "2020-13-45"])
def test_expected_timestamps_must_be_iso(value: str) -> None:
    with pytest.raises(ValidationError):
        item_updates.parse_expected(value)


def test_expected_timestamps_default_to_utc_and_blank_means_none() -> None:
    assert item_updates.parse_expected("") is None and item_updates.parse_expected(None) is None
    parsed = item_updates.parse_expected("2030-01-02T03:04:05")
    assert parsed is not None and parsed.utcoffset() is not None


# ---------------------------------------------------------------- webhooks


async def test_an_oversized_delivery_is_refused_before_any_lookup(agg: AggregatorService) -> None:
    with pytest.raises(webhooks.WebhookRefused) as err:
        await webhooks.process_webhook(
            agg, "no-such-source", headers={}, body=b"x" * (webhooks.WEBHOOK_MAX_BODY_BYTES + 1)
        )
    assert err.value.status == 413 and err.value.extra["limit"] == webhooks.WEBHOOK_MAX_BODY_BYTES


async def test_an_unknown_source_is_refused(agg: AggregatorService) -> None:
    with pytest.raises(UnknownSourceError):
        await webhooks.process_webhook(agg, "no-such-source", headers={}, body=b"{}")


async def test_a_local_source_cannot_receive_webhooks(agg: AggregatorService) -> None:
    with pytest.raises(webhooks.WebhookRefused) as err:
        await webhooks.process_webhook(agg, "local", headers={}, body=b"{}")
    assert err.value.status in {400, 503}


# ---------------------------------------------------------------- settings


@pytest.mark.parametrize(
    ("current", "new_key", "confirm", "kind"),
    [
        ("wrong", "fresh", "fresh", "current_mismatch"),
        ("old", "", "", "empty_or_unconfirmed"),
        ("old", "fresh", "other", "empty_or_unconfirmed"),
        ("old", "old", "old", "identical"),
    ],
)
def test_a_rotation_request_is_checked_in_order(
    current: str, new_key: str, confirm: str, kind: str
) -> None:
    with pytest.raises(settings.RotationRefused) as err:
        settings.check_rotation("old", current=current, new_key=new_key, confirm=confirm)
    assert err.value.kind == kind


def test_a_valid_rotation_request_returns_the_trimmed_new_key() -> None:
    assert settings.check_rotation("old", current=" old ", new_key=" new ", confirm="new ") == "new"


def test_rotation_needs_a_current_key_at_all() -> None:
    with pytest.raises(settings.RotationRefused):
        settings.check_rotation(None, current="x", new_key="y", confirm="y")


def _security(**overrides: object):
    args: dict[str, object] = {
        "allowed_origins": [" https://a.test ", ""],
        "allowed_ips": ["10.0.0.0/8", " "],
        "require_master_key_for_dashboard": True,
        "trust_proxy_headers": False,
        "client_ip": "10.1.2.3",
    }
    args.update(overrides)
    return settings.build_security_settings(**args)  # type: ignore[arg-type]


def test_security_settings_are_trimmed_and_validated() -> None:
    cfg = _security()
    assert cfg.allowed_origins == ("https://a.test",) and cfg.allowed_ips == ("10.0.0.0/8",)


def test_a_malformed_ip_is_rejected() -> None:
    with pytest.raises(ValidationError, match="not an IP"):
        _security(allowed_ips=["not-an-ip"])


def test_an_ip_list_that_locks_the_caller_out_is_rejected() -> None:
    with pytest.raises(ValidationError, match="lock you out"):
        _security(client_ip="192.168.0.9")


def test_an_empty_ip_list_never_locks_anyone_out() -> None:
    assert _security(allowed_ips=[], client_ip="192.168.0.9").allowed_ips == ()


def test_the_aggregator_guard_names_what_needs_it() -> None:
    from notesmcp.core.services import ItemService
    from notesmcp.services.guards import require_aggregator

    with pytest.raises(NotAggregatorError, match="cursor paging"):
        require_aggregator(object.__new__(ItemService), what="cursor paging")


# ---------------------------------------------------------------- shared helpers


@pytest.mark.parametrize(
    ("health", "state"),
    [("green", "ok"), ("amber", "stale"), ("red", "failing"), ("anything-else", "ok")],
)
def test_source_state_maps_every_health_light(health: str, state: str) -> None:
    from notesmcp.services.sources import source_state

    assert source_state(health) == state


async def test_require_item_and_project_return_the_row_or_say_not_found(
    agg: AggregatorService,
) -> None:
    from notesmcp.core.errors import NotFoundError
    from notesmcp.services._shared import require_item, require_project

    item = await agg.add_item(title="Row", is_task=True)
    project = await agg.create_project("Proj")
    assert (await require_item(agg, str(item.id)))["title"] == "Row"
    assert (await require_project(agg, str(project.id)))["name"] == "Proj"
    with pytest.raises(NotFoundError, match="item not found"):
        await require_item(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ")
    with pytest.raises(NotFoundError, match="project not found"):
        await require_project(agg, "01JZZZZZZZZZZZZZZZZZZZZZZZ")


@pytest.mark.parametrize(
    ("kind", "field"),
    [
        ("current_mismatch", "current"),
        ("empty_or_unconfirmed", "new_key"),
        ("identical", "new_key"),
    ],
)
def test_a_rotation_refusal_knows_which_field_it_is_about(kind: str, field: str) -> None:
    assert settings.RotationRefused(kind).field == field


async def test_a_paged_listing_knows_whether_another_page_exists(agg: AggregatorService) -> None:
    for n in range(3):
        await agg.add_item(title=f"P{n}", is_task=True)
    first = await _find(agg, limit=2)
    last = await _find(agg, limit=2, offset=2)
    assert first.has_more is True and last.has_more is False


def test_a_master_key_from_the_environment_cannot_be_rotated_and_the_reason_helps() -> None:
    with pytest.raises(settings.RotationRefused) as err:
        settings.check_rotation("old", current="old", new_key="new", confirm="new", source="env")
    assert err.value.kind == "from_environment"
    assert err.value.field == "current"
    assert "NOTESMCP_MASTER_KEY" in settings.ENV_ROTATION_MESSAGE


@pytest.mark.parametrize("source", ["file", "auto"])
def test_a_master_key_from_a_file_can_still_be_rotated(source: str) -> None:
    result = settings.check_rotation(
        "old", current="old", new_key="new", confirm="new", source=source
    )
    assert result == "new"
