"""Aggregator review, contract findings K1 to K6: each claim reproduced, or pinned with a guard.

See claudedocs/aggregator-review.md for what each test showed on the code as it was.
"""

from __future__ import annotations

import inspect

import pytest

from notesmcp.aggregator import _change_log as change_log
from notesmcp.aggregator import item_writes, provider_writes, state_writes, write_base, writes
from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.config import Settings
from notesmcp.core.errors import ReadOnlyError
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import Comment, WebhookAcceptingSource
from notesmcp.registry import lookup
from notesmcp.sources._catalog import all_sources
from tests.web.conftest import _build_aggregator

_WRITE_MODULES = (writes, write_base, item_writes, state_writes, provider_writes)


def _write_source() -> str:
    """The item write path's source, across the modules it is split into."""
    return "".join(inspect.getsource(m) for m in _WRITE_MODULES)


class _OneOpSource(BaseSource):
    name = "fake"

    async def add_comment(
        self, *, external_id: str, external_url: str | None, body: str
    ) -> Comment:
        self.seen = body
        return Comment(author="me", body=body, created_at="")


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
    missing = [op for op in write_base.REMOTE_OPS if not hasattr(UnconfiguredSource, op)]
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
    assert sorted(change_log._LOGGED_OPS - methods) == []
    assert sorted(set(change_log._ITEM_ARG) - change_log._LOGGED_OPS) == []
    assert sorted(change_log._NO_DIFF_OPS - change_log._LOGGED_OPS) == []


# A public write method that changes no item, so it is not in the item change log.
_NOT_ITEM_CHANGES = frozenset(
    {
        "accept_change", "revert_change", "restore_change", "archive_project", "unarchive_project",
        "create_project", "update_project", "create_tag", "rename_tag", "update_tag", "merge_tags",
        "delete_tag",
        "duplicate_item",
        "refresh_wikilinks", "check_parent", "check_provider_writes", "get_project", "list_links",
        "wikilink_warnings", "title_warnings", "run_once", "run_once_at_least", "next_copy_due",
    }
)  # fmt: skip


def test_k5_a_new_public_write_method_must_be_logged_or_listed_as_not_an_item_change() -> None:
    public = {
        n
        for n, f in inspect.getmembers(writes.WritesCollaborator, inspect.iscoroutinefunction)
        if not n.startswith("_")
    }
    assert sorted(public - change_log._LOGGED_OPS - _NOT_ITEM_CHANGES) == []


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
    assert settings.ratelimit_floor("github") == lookup.get("github").sync.ratelimit_floor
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
    from pathlib import Path

    root = Path(writes.__file__).resolve().parents[1]
    sites = [
        p.relative_to(root).as_posix()
        for p in sorted(root.rglob("*.py"))
        if "def safe_close(" in p.read_text(encoding="utf-8")
    ]
    assert sites == ["aggregator/sync.py"], sites


def test_k3_only_the_stub_module_tests_whether_a_source_is_unconfigured() -> None:
    from pathlib import Path

    root = Path(writes.__file__).resolve().parents[1]
    sites = [
        f"{p.relative_to(root).as_posix()}:{n}"
        for p in sorted(root.rglob("*.py"))
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if "isinstance(" in line and "UnconfiguredSource" in line
    ]
    assert len(sites) == 1 and sites[0].startswith("aggregator/_stub.py"), sites


async def test_k3_both_is_configured_answers_agree() -> None:
    svc = await _build_aggregator()
    for name in svc.sources:
        assert svc.is_configured(name) == svc._sync.is_configured(name)


async def test_c2_rebuilding_a_source_needs_admin_scope() -> None:
    from notesmcp.security.scope import Actor, acting_as

    svc = await _build_aggregator()
    reader = Actor(prefix="nmcp_x", label="reader", scope="read", kind="agent")
    with acting_as(reader), pytest.raises(Exception, match=r"admin|scope|permission|forbidden"):
        await svc.rebuild_source("github")


def test_c1_the_read_back_check_is_written_once() -> None:
    text = _write_source()
    assert text.count("vanished") <= 2, f"{text.count('vanished')} copies of the read-back check"


def test_c1_a_row_is_written_through_few_call_sites() -> None:
    text = _write_source()
    assert text.count("_cache.upsert_item(") <= 2, "item rows are spelled out column by column"
    assert text.count("_cache.upsert_project(") <= 2, (
        "project rows are spelled out column by column"
    )


def test_c1_the_two_remote_label_writes_share_their_drift_handling() -> None:
    assert _write_source().count('"tag_mirror_drift"') == 1


def test_c1_local_item_edits_share_one_lock_read_check_write_sequence() -> None:
    text = _write_source()
    assert text.count("async with self._lock(LOCAL_SOURCE):") <= 4


def test_c1_the_write_modules_stay_split_along_their_sections() -> None:
    sizes = {m.__name__: len(inspect.getsource(m).splitlines()) for m in _WRITE_MODULES}
    assert max(sizes.values()) <= 500, sizes


async def test_c1_the_moved_project_writes_are_still_guarded_by_scope() -> None:
    from notesmcp.security.scope import Actor, ScopeError, acting_as

    svc = await _build_aggregator()
    reader = Actor(prefix="nmcp_r", label="reader", scope="read", kind="agent")
    with acting_as(reader), pytest.raises(ScopeError):
        await svc._writes.create_project("Nope")


@pytest.mark.parametrize(
    ("method", "args"),
    [
        ("revert_change", (1,)),
        ("restore_change", (1,)),
        ("accept_change", (1,)),
        ("link_items", ()),
        ("unlink_items", ()),
    ],
)
async def test_c1_the_review_and_link_writes_are_guarded_after_the_move(
    method: str, args: tuple[object, ...]
) -> None:
    from notesmcp.security.scope import Actor, ScopeError, acting_as

    svc = await _build_aggregator()
    reader = Actor(prefix="nmcp_r", label="reader", scope="read", kind="agent")
    kwargs = {"from_item_id": "a", "to_item_id": "b"} if "link" in method else {}
    with acting_as(reader), pytest.raises(ScopeError):
        await getattr(svc._writes, method)(*args, **kwargs)
