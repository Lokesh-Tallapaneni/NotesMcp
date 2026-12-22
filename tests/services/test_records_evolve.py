"""Schema evolution: enforce switch, persisted violations, version history, the failure log."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import ConflictError, NotFoundError, RecordValidationError
from notesmcp.core.records import FieldDef, FieldKind, RecordTypeDef
from notesmcp.services import record_history, record_reads, record_types, records
from tests.web.conftest import _build_aggregator

AUTHOR = "tester"


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _loose(mode: str = "report") -> RecordTypeDef:
    return RecordTypeDef(
        name="Loose",
        purpose="",
        fields=(FieldDef("n", FieldKind.NUMBER, minimum=0), FieldDef("tag", FieldKind.TEXT)),
        mode=mode,  # type: ignore[arg-type]
    )


async def _setup(agg: AggregatorService, mode: str = "report") -> tuple[str, dict[str, Any]]:
    project = str((await agg.create_project("Evolve")).id)
    row = await record_types.define_type(agg, project, _loose(mode), author=AUTHOR)
    return project, row


async def _write(
    agg: AggregatorService, project: str, values: dict[str, Any], **kwargs: Any
) -> records.WriteResult:
    return await records.write_record(agg, project, "Loose", values, author=AUTHOR, **kwargs)


async def test_switching_to_enforce_is_refused_while_records_violate(
    agg: AggregatorService,
) -> None:
    project, row = await _setup(agg)
    bad = await _write(agg, project, {"n": -1})
    with pytest.raises(ConflictError, match="1 record"):
        await record_types.set_mode(agg, row["id"], "enforce", author=AUTHOR)
    await _write(agg, project, {"n": 5}, record_id=bad.record["id"])
    switched = await record_types.set_mode(agg, row["id"], "enforce", author=AUTHOR)
    assert switched["mode"] == "enforce" and switched["version"] == 2


async def test_switching_back_to_report_is_always_allowed(agg: AggregatorService) -> None:
    _, row = await _setup(agg, "enforce")
    switched = await record_types.set_mode(agg, row["id"], "report", author=AUTHOR)
    assert switched["mode"] == "report"
    with pytest.raises(RecordValidationError):
        await record_types.set_mode(agg, row["id"], "loud", author=AUTHOR)


async def test_a_report_mode_write_records_its_violations_and_a_fix_clears_them(
    agg: AggregatorService,
) -> None:
    project, _ = await _setup(agg)
    bad = await _write(agg, project, {"n": -1})
    listed = await record_history.list_violations(agg, project, "Loose")
    assert listed["total"] == 1 and listed["next_cursor"] is None and "shown" not in listed
    (row,) = listed["items"]
    assert row["id"] == bad.record["id"] and row["errors"][0]["rule"] == "minimum"
    assert row["summary"]["id"] == bad.record["id"]
    await _write(agg, project, {"n": 3}, record_id=bad.record["id"])
    assert (await record_history.list_violations(agg, project, "Loose"))["total"] == 0


async def test_editing_a_type_recomputes_the_violation_list_and_stamps_the_version(
    agg: AggregatorService,
) -> None:
    project, row = await _setup(agg)
    first = await _write(agg, project, {"n": 1})
    second = await _write(agg, project, {"n": 2})
    edited = replace(
        _loose(), fields=(*_loose().fields, FieldDef("owner", FieldKind.TEXT, required=True))
    )
    await record_types.edit_type(agg, row["id"], edited, author=AUTHOR, confirm_breaking=True)
    listed = await record_history.list_violations(agg, project, "Loose")
    assert listed["total"] == 2
    assert {r["id"] for r in listed["items"]} == {first.record["id"], second.record["id"]}
    assert {r["errors"][0]["rule"] for r in listed["items"]} == {"required"}
    stored = await agg.cache.records.get_record(first.record["id"])
    assert stored is not None and stored["validated_version"] == 2


async def test_the_violation_list_filters_by_rule_and_field(agg: AggregatorService) -> None:
    project, _ = await _setup(agg)
    await _write(agg, project, {"n": -1})
    await _write(agg, project, {"n": "x"})
    by_rule = await record_history.list_violations(agg, project, "Loose", rule="minimum")
    by_path = await record_history.list_violations(agg, project, "Loose", path="n")
    other = await record_history.list_violations(agg, project, "Loose", path="tag")
    assert (by_rule["total"], by_path["total"], other["total"]) == (1, 2, 0)


async def test_deleting_a_record_drops_its_violation_row(agg: AggregatorService) -> None:
    project, _ = await _setup(agg)
    bad = await _write(agg, project, {"n": -1})
    await records.delete_record(agg, bad.record["id"])
    assert (await record_history.list_violations(agg, project, "Loose"))["total"] == 0


async def test_describe_types_shows_the_violation_count_only_when_there_is_one(
    agg: AggregatorService,
) -> None:
    project, _ = await _setup(agg)
    clean = await record_types.describe_types(agg, project)
    assert "violations" not in clean["types"][0]
    await _write(agg, project, {"n": -1})
    one = await record_types.describe_types(agg, project)
    assert one["types"][0]["violations"] == 1
    assert (await record_types.describe_type(agg, project, "Loose"))["violations"] == 1


async def test_the_violation_list_is_empty_for_an_unknown_type(agg: AggregatorService) -> None:
    project, _ = await _setup(agg)
    with pytest.raises(NotFoundError):
        await record_history.list_violations(agg, project, "Nope")


async def test_version_history_lists_each_save_with_its_sentence(agg: AggregatorService) -> None:
    project, row = await _setup(agg)
    edited = replace(_loose(), fields=(*_loose().fields, FieldDef("note", FieldKind.TEXT)))
    await record_types.edit_type(agg, row["id"], edited, author="alice")
    versions = (await record_history.list_versions(agg, project, "Loose")).window
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[0]["summary"] == "Added field note" and versions[0]["author"] == "alice"
    assert versions[1]["summary"] == "Created" and versions[1]["created_at"]


async def _enforced(agg: AggregatorService) -> str:
    project, _ = await _setup(agg, "enforce")
    return project


async def test_a_rejected_write_is_logged_with_its_payload_and_errors(
    agg: AggregatorService,
) -> None:
    project = await _enforced(agg)
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": -5})
    log = await record_history.list_failures(agg, project)
    assert log["total"] == 1 and log["next_cursor"] is None and "shown" not in log
    (entry,) = log["items"]
    assert entry["type_name"] == "Loose" and entry["count"] == 1 and entry["author"] == AUTHOR
    assert entry["payload"]["values"] == {"n": -5}
    assert entry["errors"][0]["rule"] == "minimum"


async def test_repeated_identical_failures_collapse_into_one_entry_with_a_count(
    agg: AggregatorService,
) -> None:
    project = await _enforced(agg)
    for _ in range(3):
        with pytest.raises(RecordValidationError):
            await _write(agg, project, {"n": -5})
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": "x"})
    log = await record_history.list_failures(agg, project)
    assert log["total"] == 2
    assert sorted(e["count"] for e in log["items"]) == [1, 3]


async def test_only_validation_failures_are_logged(agg: AggregatorService) -> None:
    project = await _enforced(agg)
    with pytest.raises(NotFoundError):
        await _write(agg, project, {"n": 1}, record_id="nope")
    assert (await record_history.list_failures(agg, project))["total"] == 0


async def test_old_failures_age_out_when_a_new_one_is_logged(agg: AggregatorService) -> None:
    project = await _enforced(agg)
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": -5})
    old = (datetime.now(UTC) - timedelta(days=90)).isoformat()
    await agg.cache._require_conn().execute("UPDATE record_failures SET last_at = ?", (old,))
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": "x"})
    log = await record_history.list_failures(agg, project)
    assert log["total"] == 1 and log["items"][0]["payload"]["values"] == {"n": "x"}


async def test_the_log_keeps_only_the_newest_entries(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = await _enforced(agg)
    monkeypatch.setattr(record_history, "MAX_FAILURES", 3)
    mistakes = [{"n": -1}, {"n": "x"}, {"tag": 5}, {"zzz": 1}, {"yyy": 1}]
    for values in mistakes:
        with pytest.raises(RecordValidationError):
            await _write(agg, project, values)
    kept = await record_history.list_failures(agg, project)
    assert kept["total"] == 3
    assert [e["payload"]["values"] for e in kept["items"]] == [{"yyy": 1}, {"zzz": 1}, {"tag": 5}]


async def test_a_huge_rejected_payload_is_kept_only_in_outline(agg: AggregatorService) -> None:
    project = await _enforced(agg)
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"tag": "x" * 70_000})
    (entry,) = (await record_history.list_failures(agg, project))["items"]
    assert entry["payload"]["values"] is None and entry["payload"]["clipped"] is True
    assert json.dumps(entry)[:1] == "{"


async def test_a_failure_can_be_dismissed_and_filtered_by_type(agg: AggregatorService) -> None:
    project = await _enforced(agg)
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": -5})
    (entry,) = (await record_history.list_failures(agg, project, "Loose"))["items"]
    assert (await record_history.list_failures(agg, project, "Other"))["total"] == 0
    await record_history.dismiss_failure(agg, entry["id"])
    assert (await record_history.list_failures(agg, project))["total"] == 0
    with pytest.raises(NotFoundError):
        await record_history.dismiss_failure(agg, entry["id"])


async def test_a_logged_failure_can_be_fixed_and_resubmitted(agg: AggregatorService) -> None:
    project = await _enforced(agg)
    with pytest.raises(RecordValidationError):
        await _write(agg, project, {"n": -5})
    (entry,) = (await record_history.list_failures(agg, project))["items"]
    fixed = {**entry["payload"]["values"], "n": 5}
    made = await _write(agg, project, fixed)
    assert made.created is True
    found = await record_reads.find_records(agg, project, "Loose")
    assert found["total"] == 1


async def test_fixing_a_violation_between_pages_skips_no_other(agg: AggregatorService) -> None:
    # B-B2 for the violations list: an offset page shifted when a row before it was fixed.
    project, _ = await _setup(agg)
    bad = [str((await _write(agg, project, {"n": -1 - i})).record["id"]) for i in range(5)]
    page = await record_history.list_violations(agg, project, "Loose", limit=2)
    seen = [r["id"] for r in page["items"]]
    await _write(agg, project, {"n": 1}, record_id=seen[0])
    while page["next_cursor"]:
        page = await record_history.list_violations(
            agg, project, "Loose", limit=2, cursor=page["next_cursor"]
        )
        seen += [r["id"] for r in page["items"]]
    assert seen == bad


async def test_a_new_rejected_write_between_pages_repeats_no_entry(
    agg: AggregatorService,
) -> None:
    project, _ = await _setup(agg, "enforce")
    mistakes = [
        [{"path": "n", "rule": "minimum"}],
        [{"path": "n", "rule": "type"}],
        [{"path": "tag", "rule": "type"}],
        [{"path": "n", "rule": "minimum"}, {"path": "tag", "rule": "type"}],
        [{"path": "n", "rule": "type"}, {"path": "tag", "rule": "type"}],
    ]

    async def log(errors: list[dict[str, str]]) -> None:
        await record_history.log_failure(
            agg,
            project,
            "Loose",
            {"n": 0},
            record_id=None,
            upsert=False,
            errors=errors,
            author=AUTHOR,
        )

    for errors in mistakes:
        await log(errors)
    page = await record_history.list_failures(agg, project, "Loose", limit=2)
    seen = [r["id"] for r in page["items"]]
    await log([{"path": "zzz", "rule": "unknown_field"}])
    while page["next_cursor"]:
        page = await record_history.list_failures(
            agg, project, "Loose", limit=2, cursor=page["next_cursor"]
        )
        seen += [r["id"] for r in page["items"]]
    assert len(seen) == len(set(seen)) == 5


async def test_a_field_added_with_a_default_is_given_to_the_records_already_stored(
    agg: AggregatorService,
) -> None:
    # Adding a defaulted field is not breaking because the default fills it; the old records
    # must then hold it, or a filter on it misses them.
    project, row = await _setup(agg)
    old = await _write(agg, project, {"n": 1})
    edited = replace(
        _loose(), fields=(*_loose().fields, FieldDef("resolved", FieldKind.BOOLEAN, default=False))
    )
    await record_types.edit_type(agg, row["id"], edited, author=AUTHOR)
    found = await record_reads.find_records(
        agg,
        project,
        "Loose",
        filters=[record_reads.RecordFilter("resolved", "eq", False)],
        fields=["resolved"],
    )
    assert [r["id"] for r in found["items"]] == [old.record["id"]]
    stored = await agg.cache.records.get_record(old.record["id"])
    assert stored is not None and stored["data"]["resolved"] is False


async def test_the_violation_list_reads_its_records_in_one_go(
    agg: AggregatorService, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Before, each listed violation read its record on its own.
    project, _ = await _setup(agg)
    for n in range(3):
        await _write(agg, project, {"n": -1 - n})
    one_by_one: list[str] = []
    real = agg.cache.records.get_record

    async def counted(record_id: str) -> Any:
        one_by_one.append(record_id)
        return await real(record_id)

    monkeypatch.setattr(agg.cache.records, "get_record", counted)
    listed = await record_history.list_violations(agg, project, "Loose")
    assert listed["total"] == 3 and len(listed["items"]) == 3
    assert one_by_one == []
