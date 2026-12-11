"""A transaction-mode pooler drops session state (the single-writer lock), so it is refused."""

from __future__ import annotations

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.storage.url import parse_database_url

_LOGIN = "u:s3cret"


@pytest.mark.parametrize(
    ("raw", "hint"),
    [
        (
            f"postgresql://{_LOGIN}@ep-cool-name-123-pooler.eu-central-1.aws.neon.tech/notes",
            "-pooler",
        ),
        (
            f"postgresql://{_LOGIN}@aws-0-eu-central-1.pooler.supabase.com:6543/postgres",
            "5432",
        ),
    ],
    ids=["neon-pooler-host", "supabase-transaction-port"],
)
def test_a_transaction_pooler_is_refused_with_the_endpoint_to_use(raw: str, hint: str) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_database_url(raw)
    message = str(caught.value)
    assert "pooler" in message and hint in message
    assert "s3cret" not in message, "the password never appears in an error"


@pytest.mark.parametrize(
    "raw",
    [
        "postgresql://ep-cool-name-123.eu-central-1.aws.neon.tech/notes",
        "postgresql://aws-0-eu-central-1.pooler.supabase.com:5432/postgres",
        "postgresql://db.abcd.supabase.co:5432/postgres",
    ],
    ids=["neon-direct", "supabase-session", "supabase-direct"],
)
def test_a_direct_or_session_endpoint_is_accepted(raw: str) -> None:
    assert parse_database_url(raw).host is not None
