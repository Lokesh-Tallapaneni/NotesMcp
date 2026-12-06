from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import ItemId
from notesmcp.core.models import (
    MAX_TITLE_LEN,
    Item,
    first_line,
    normalize_tag_name,
    validate_title,
)
from notesmcp.core.views import classify_activity


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(
    *,
    is_task: bool = False,
    done: bool = False,
    done_at: datetime | None = None,
    archived: bool = False,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> Item:
    created = created_at or _now()
    return Item(
        source="local",
        id=ItemId("01HXYZ" + "A" * 20),
        title="t",
        body="",
        is_task=is_task,
        done=done,
        done_at=done_at,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=created,
        updated_at=updated_at or created,
        archived=archived,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Work", "work"),
        ("  Side Project ", "side-project"),
        ("multi word tag", "multi-word-tag"),
        ("AlReAdYlower", "alreadylower"),
    ],
)
def test_normalize_tag_name_lowercases_and_hyphenates(raw: str, expected: str) -> None:
    assert normalize_tag_name(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "\t\n"])
def test_normalize_tag_name_empty_raises(raw: str) -> None:
    with pytest.raises(ValidationError) as exc:
        normalize_tag_name(raw)
    assert exc.value.field == "tags"
    assert exc.value.reason == "tag name must not be empty"


def test_classify_archived_dominates() -> None:
    # archived wins even when also done
    when = _now()
    item = _item(
        is_task=True,
        done=True,
        done_at=when,
        archived=True,
        created_at=when - timedelta(days=1),
        updated_at=when,
    )
    assert classify_activity(item) == ("archived", when)


def test_classify_completed_over_edited() -> None:
    when_done = _now()
    item = _item(
        is_task=True,
        done=True,
        done_at=when_done,
        created_at=when_done - timedelta(days=1),
        updated_at=when_done,
    )
    kind, _ = classify_activity(item)
    assert kind == "completed"


def test_classify_edited_over_created() -> None:
    created = _now() - timedelta(days=2)
    updated = _now()
    item = _item(created_at=created, updated_at=updated)
    assert classify_activity(item) == ("edited", updated)


def test_classify_created_when_unchanged() -> None:
    created = _now()
    item = _item(created_at=created, updated_at=created)
    assert classify_activity(item) == ("created", created)


def test_validate_title_strips() -> None:
    assert validate_title("  hello  ") == "hello"


@pytest.mark.parametrize("raw", ["", "   ", "\t"])
def test_validate_title_empty_raises(raw: str) -> None:
    with pytest.raises(ValidationError) as exc:
        validate_title(raw)
    assert exc.value.field == "title"
    assert exc.value.reason == "must not be empty"


def test_validate_title_too_long_raises() -> None:
    with pytest.raises(ValidationError) as exc:
        validate_title("x" * (MAX_TITLE_LEN + 1))
    assert exc.value.field == "title"
    assert exc.value.reason == f"must be <= {MAX_TITLE_LEN} chars"


def test_validate_title_at_cap_passes() -> None:
    title = "x" * MAX_TITLE_LEN
    assert validate_title(title) == title


def test_first_line_picks_first_non_blank() -> None:
    assert first_line("\n  \nfirst real line\nsecond") == "first real line"


def test_first_line_truncates_to_cap() -> None:
    body = "x" * (MAX_TITLE_LEN + 50)
    assert first_line(body) == "x" * MAX_TITLE_LEN


def test_first_line_empty_body_returns_empty() -> None:
    assert first_line("") == ""
    assert first_line("   \n\t\n") == ""
