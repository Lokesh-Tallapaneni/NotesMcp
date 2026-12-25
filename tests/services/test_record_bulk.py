"""One action on many records: set a field, archive, restore and delete, record by record."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.aggregator.agent_rules import HOLD_DELETES
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import HeldByRuleError, StaleWriteError, ValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import record_bulk, record_types, records
from notesmcp.services.record_reads import RecordFilter
from tests.records_shapes import job_types
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"
AGENT = Actor(prefix="nmk_agent", label="claude-desktop", scope="write")


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


async def _project(agg: AggregatorService, mode: str = "enforce") -> str:
    project = str((await agg.create_project("Jobs")).id)
    for definition in job_types(mode).values():  # type: ignore[arg-type]
        await record_types.define_type(agg, project, definition, author=AUTHOR)
    return project


async def _write(
    agg: AggregatorService, project: str, type_name: str, values: dict[str, Any]
) -> str:
    result = await records.write_record(agg, project, type_name, values, author=AUTHOR)
    return str(result.record["id"])


async def _companies(agg: AggregatorService, project: str, *names: str) -> list[str]:
    return [await _write(agg, project, "Company", {"name": n}) for n in names]


async def _bulk(
    agg: AggregatorService, project: str, type_name: str, action: str, **kwargs: Any
) -> Any:
    return await record_bulk.bulk_records(
        agg,
        project,
        type_name,
        action,
        author=AUTHOR,
        **kwargs,  # type: ignore[arg-type]
    )


async def _data(agg: AggregatorService, record_id: str) -> dict[str, Any]:
    record = await agg.cache.records.get_record(record_id)
    assert record is not None
    return dict(record["data"])


async def test_set_field_changes_each_record_and_keeps_what_was_there(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    a, b = await _companies(agg, project, "Acme", "Beta")
    await records.write_record(
        agg, project, "Company", {"website": "a.example.com"}, record_id=a, author=AUTHOR
    )
    result = await _bulk(
        agg, project, "Company", "set_field", ids=[a, b], field="website", value="x.example.com"
    )
    assert (result.matched, result.applied, result.skipped) == (2, 2, 0)
    assert [r.previous for r in result.results] == [{"website": "a.example.com"}, {"website": None}]
    assert (await _data(agg, a))["website"] == (await _data(agg, b))["website"] == "x.example.com"


async def test_null_clears_and_a_required_field_is_refused_per_record_in_enforce_mode(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    (a,) = await _companies(agg, project, "Acme")
    refused = await _bulk(agg, project, "Company", "set_field", ids=[a], field="name", value=None)
    (row,) = refused.results
    assert row.ok is False and row.error == "record_invalid"
    assert row.details is not None and row.details["errors"][0]["rule"] == "required"
    assert (await _data(agg, a))["name"] == "Acme"


async def test_report_mode_stores_the_break_and_records_it(agg: AggregatorService) -> None:
    project = await _project(agg, mode="report")
    (a,) = await _companies(agg, project, "Acme")
    result = await _bulk(
        agg, project, "Company", "set_field", ids=[a], field="name", value="x" * 201
    )
    assert result.applied == 1
    assert (await _data(agg, a))["name"] == "x" * 201


async def test_a_key_clash_fails_only_its_own_record(agg: AggregatorService) -> None:
    project = await _project(agg)
    a, b, _c = await _companies(agg, project, "Acme", "Beta", "Gamma")
    result = await _bulk(
        agg, project, "Company", "set_field", ids=[a, b], field="name", value="Gamma"
    )
    assert [r.ok for r in result.results] == [False, False]
    assert all(
        r.error == "conflict" and r.details and r.details["existing_id"] for r in result.results
    )
    assert (await _data(agg, a))["name"] == "Acme"


async def test_filters_pick_the_records_and_an_empty_match_changes_nothing(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    await _companies(agg, project, "Acme", "Acme Labs", "Beta")
    picked = await _bulk(
        agg, project, "Company", "archive", filters=[RecordFilter("name", "contains", "Acme")]
    )
    assert picked.applied == 2
    assert all(r.previous == {"archived": False} for r in picked.results)
    none = await _bulk(agg, project, "Company", "archive", filters=[], q="nothing like this")
    assert (none.matched, none.applied) == (0, 0)


async def test_restore_finds_archived_records_and_undo_puts_them_back(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    a, b = await _companies(agg, project, "Acme", "Beta")
    await _bulk(agg, project, "Company", "archive", ids=[a, b])
    restored = await _bulk(agg, project, "Company", "restore", filters=[])
    assert restored.applied == 2 and all(r.previous == {"archived": True} for r in restored.results)
    record = await agg.cache.records.get_record(a)
    assert record is not None and not record["archived"]


async def test_delete_skips_a_record_still_used_and_names_who_uses_it(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    used, free = await _companies(agg, project, "Used", "Free")
    await _write(agg, project, "Contact", {"name": "Ann", "company": used})
    gone = await _bulk(agg, project, "Company", "delete", ids=[used, free])
    assert [(r.item_id, r.ok, r.error) for r in gone.results] == [
        (used, False, "conflict"),
        (free, True, None),
    ]
    assert gone.results[0].details and gone.results[0].details["referrers"][0]["title"] == "Ann"
    store = agg.cache.records
    assert await store.get_record(used) is not None and await store.get_record(free) is None


async def test_records_pointing_at_each_other_inside_the_selection_are_all_deleted(
    agg: AggregatorService,
) -> None:
    project = str((await agg.create_project("Tree")).id)
    node = RecordTypeDef(
        name="Node",
        purpose="A tree",
        fields=(
            FieldDef("name", FieldKind.TEXT, required=True),
            FieldDef("parent", FieldKind.REFERENCE, target_type="Node"),
        ),
        summary_fields=("name",),
        key_fields=("name",),
    )
    await record_types.define_type(agg, project, node, author=AUTHOR)
    root = await _write(agg, project, "Node", {"name": "root"})
    middle = await _write(agg, project, "Node", {"name": "middle", "parent": root})
    leaf = await _write(agg, project, "Node", {"name": "leaf", "parent": middle})
    gone = await _bulk(agg, project, "Node", "delete", ids=[root, middle, leaf])
    assert [r.ok for r in gone.results] == [True, True, True]


async def test_ids_of_another_type_or_unknown_are_not_found(agg: AggregatorService) -> None:
    project = await _project(agg)
    (a,) = await _companies(agg, project, "Acme")
    contact = await _write(agg, project, "Contact", {"name": "Ann"})
    result = await _bulk(agg, project, "Company", "archive", ids=[a, contact, "nope"])
    assert [(r.ok, r.error) for r in result.results] == [
        (True, None),
        (False, "not_found"),
        (False, "not_found"),
    ]


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({}, "ids"),
        ({"ids": ["x"], "filters": []}, "ids"),
        ({"ids": ["x"] * 1001}, "ids"),
        ({"ids": ["x"], "field": "name"}, "field"),
    ],
)
async def test_a_bad_choice_is_refused(
    agg: AggregatorService, kwargs: dict[str, Any], field: str
) -> None:
    project = await _project(agg)
    with pytest.raises(ValidationError) as caught:
        await _bulk(agg, project, "Company", "archive", **kwargs)
    assert caught.value.field == field


@pytest.mark.parametrize("field", [None, "nope", "tags", "salary", "contacts"])
async def test_set_field_needs_one_settable_field(
    agg: AggregatorService, field: str | None
) -> None:
    project = await _project(agg)
    with pytest.raises(ValidationError):
        await _bulk(agg, project, "Job", "set_field", filters=[], field=field, value="x")


async def test_more_matches_than_the_limit_is_refused(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _project(agg)
    await _companies(agg, project, "A", "B", "C")
    monkeypatch.setattr(record_bulk, "MAX_RECORDS", 2)
    with pytest.raises(ValidationError, match="narrow your filter"):
        await _bulk(agg, project, "Company", "archive", filters=[])


async def test_the_hold_rule_holds_an_agents_record_archive_and_delete(
    agg: AggregatorService,
) -> None:
    project = await _project(agg)
    a, b = await _companies(agg, project, "Acme", "Beta")
    await agg.cache.agents.set_agent_rule(HOLD_DELETES, True)
    with acting_as(AGENT):
        with pytest.raises(HeldByRuleError):
            await records.archive_record(agg, a, True)
        with pytest.raises(HeldByRuleError):
            await records.delete_record(agg, a)
        held = await _bulk(agg, project, "Company", "delete", ids=[a, b])
        assert [r.error for r in held.results] == ["held_by_rule", "held_by_rule"]
        # Bringing a record back is never held.
        assert (await records.archive_record(agg, a, False))["archived"] in (0, False)
        handle = await record_types.require_type(agg, project, "Company")
        with pytest.raises(HeldByRuleError):
            await record_types.archive_type(agg, str(handle.row["id"]))
    store = agg.cache.records
    assert await store.get_record(a) is not None and await store.get_record(b) is not None
    # People are never held.
    assert (await records.archive_record(agg, a, True))["archived"]


async def test_a_stale_archive_is_refused(agg: AggregatorService) -> None:
    project = await _project(agg)
    (a,) = await _companies(agg, project, "Acme")
    with pytest.raises(StaleWriteError):
        await records.archive_record(
            agg, a, True, expected_updated_at=datetime(2000, 1, 1, tzinfo=UTC)
        )


async def test_records_named_by_id_are_read_in_one_go(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Before, each id was its own read.
    project = await _project(agg)
    ids = await _companies(agg, project, "Acme", "Beta", "Cara")
    handle = await record_types.require_type(agg, project, "Company")
    one_by_one: list[str] = []
    real = agg.cache.records.get_record

    async def counted(record_id: str) -> Any:
        one_by_one.append(record_id)
        return await real(record_id)

    monkeypatch.setattr(agg.cache.records, "get_record", counted)
    picked, missing = await record_bulk._picked(
        agg, handle, [*ids, ids[0], "rec_missing"], (), None, False
    )
    assert [r["id"] for r in picked] == ids and missing == ["rec_missing"]
    assert one_by_one == []


async def test_a_bulk_delete_holds_the_writer_one_batch_at_a_time(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It held one transaction for every selected record (up to 1,000), so every other write
    waited; the other bulk actions already go in batches of 100 (S1-05)."""
    project = await _project(agg)
    ids = await _companies(agg, project, *(f"Co {n}" for n in range(2 * record_bulk.BATCH + 5)))
    opened = 0
    real = agg.cache.transaction

    def counting() -> Any:
        nonlocal opened
        if agg.cache._db.current_block() is None:  # a top-level block, not a savepoint
            opened += 1
        return real()

    monkeypatch.setattr(agg.cache, "transaction", counting)
    gone = await _bulk(agg, project, "Company", "delete", ids=ids)
    assert all(r.ok for r in gone.results)
    assert opened == 3


async def test_a_record_that_cannot_be_deleted_is_refused_and_the_run_goes_on(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Batches commit on their own now: a failure in a later batch raised, though earlier
    batches were already deleted for good, and the caller got an error (code review of #241)."""
    from notesmcp.core.errors import AdapterError

    project = await _project(agg)
    ids = await _companies(agg, project, *(f"Co {n}" for n in range(record_bulk.BATCH + 5)))
    broken = ids[record_bulk.BATCH + 1]
    real = agg.cache.records.delete_record

    async def failing(record_id: str) -> Any:
        if record_id == broken:
            raise AdapterError(backend="sqlite", message="database is locked")
        return await real(record_id)

    monkeypatch.setattr(agg.cache.records, "delete_record", failing)
    gone = await _bulk(agg, project, "Company", "delete", ids=ids)
    refused = [r.item_id for r in gone.results if not r.ok]
    assert refused == [broken]
    assert sum(r.ok for r in gone.results) == len(ids) - 1


async def test_a_bulk_set_field_reads_the_type_once_per_batch(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each record's write re-read and re-parsed the type, up to 1,000 times inside the write
    block (S1-04); now once to start and once per batch of 100."""
    project = await _project(agg, mode="report")
    ids = await _companies(agg, project, *(f"Co {n}" for n in range(2 * record_bulk.BATCH + 5)))
    reads = 0
    real = agg.cache.records.find_record_type

    async def counting(*args: Any, **kwargs: Any) -> Any:
        nonlocal reads
        reads += 1
        return await real(*args, **kwargs)

    monkeypatch.setattr(agg.cache.records, "find_record_type", counting)
    done = await _bulk(
        agg, project, "Company", "set_field", ids=ids, field="website", value="https://x.io"
    )
    assert all(r.ok for r in done.results), done.results[:1]
    assert reads <= 4


async def test_a_type_gone_between_batches_refuses_the_rest_and_keeps_what_was_done(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The type read that starts a batch raised out of the request when the type was archived
    between batches, losing the results of the batches already committed (CodeRabbit on #241)."""
    project = await _project(agg, mode="report")
    ids = await _companies(agg, project, *(f"Co {n}" for n in range(record_bulk.BATCH + 5)))
    reads = 0
    real = agg.cache.records.find_record_type

    async def gone_on_the_second_batch(*args: Any, **kwargs: Any) -> Any:
        nonlocal reads
        reads += 1
        return None if reads == 3 else await real(*args, **kwargs)

    monkeypatch.setattr(agg.cache.records, "find_record_type", gone_on_the_second_batch)
    done = await _bulk(
        agg, project, "Company", "set_field", ids=ids, field="website", value="https://x.io"
    )
    ok = [r for r in done.results if r.ok]
    refused = [r for r in done.results if not r.ok]
    assert len(ok) == record_bulk.BATCH and all(r.previous is not None for r in ok)
    assert len(refused) == 5 and {r.error for r in refused} == {"not_found"}
