"""README claims that must match the code: commands, webhook secrets, the event stream."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _scripts() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return set(data["project"]["scripts"])


def test_every_command_the_docs_run_is_installed() -> None:
    docs = README + (ROOT / "ecosystem.config.cjs").read_text(encoding="utf-8")
    run = set(re.findall(r"(?:uv run |^|\s)(notesmcp(?:-[a-z]+)?)(?= |$|\n|\")", docs, re.M))
    run |= set(re.findall(r"run (notesmcp(?:-[a-z]+)?)", docs))
    assert run, "the docs name no command"
    assert run <= _scripts(), f"not installed: {sorted(run - _scripts())}"


def test_the_installed_command_is_the_single_notesmcp_binary() -> None:
    assert _scripts() == {"notesmcp"}


def test_the_readme_does_not_promise_unsigned_webhooks_are_accepted() -> None:
    assert "accept (useful for local testing)" not in README
    assert "503 webhook_secret_required" in README


def test_the_readme_does_not_claim_the_dashboard_opens_an_event_stream() -> None:
    static = ROOT / "src" / "notesmcp" / "web" / "static"
    uses_sse = any(
        "EventSource" in p.read_text(encoding="utf-8")
        for p in static.glob("*.js")
        if not p.name.endswith(".min.js")
    )
    claims_sse = "opens an EventSource" in README or "dashboards subscribe to" in README
    assert claims_sse == uses_sse


def test_the_readme_walks_install_run_connect_sources_deploy_in_that_order() -> None:
    headings = [line[3:].strip() for line in README.splitlines() if line.startswith("## ")]
    assert headings[0] == "Quick start"
    order = [
        "Claude Code wiring",
        "Claude Desktop wiring",
        "Remote sources",
        "Deploy (single-host Linux, personal use)",
        "Settings that are no longer read",
    ]
    positions = [headings.index(h) for h in order]
    assert positions == sorted(positions), "the retired settings come after the setup path"


def test_the_quick_start_lists_the_prerequisites_and_the_first_run_steps() -> None:
    quick = README.split("## Quick start", 1)[1].split("\n## ", 1)[0]
    for needle in (
        "Python 3.11",
        "uv",
        "git",
        "notesmcp --web",
        "setup address",
        "Connect an AI tool",
    ):
        assert needle in quick, needle


def test_the_readme_names_the_record_tools_and_their_response_cap() -> None:
    from notesmcp.config import Settings

    record_tools = (
        "create_record_type",
        "update_record_type",
        "list_record_types",
        "get_record_type",
        "find_records",
        "write_record",
        "bulk_records",
        "list_record_comments",
    )
    for tool in record_tools:
        assert f"`{tool}`" in README, f"the README does not name {tool}"
    assert "NOTESMCP_RECORDS_MAX_RESPONSE_CHARS" in README
    assert Settings().records_max_response_chars == 20_000
    assert "20000" in README


def test_the_readme_describes_the_record_pages_and_the_failure_log_setting() -> None:
    from notesmcp.config import Settings

    assert "/records" in README and "schema editor" in README
    assert "NOTESMCP_RECORDS_FAILURE_RETENTION_DAYS" in README
    assert Settings().records_failure_retention_days == 30
    assert "30" in README


def test_the_readme_names_every_credential_variable_of_every_source() -> None:
    from notesmcp.sources._catalog import all_sources

    missing = [
        f"{entry.name}: {field.env_var}"
        for entry in all_sources()
        for field in entry.cls.CREDENTIAL_SCHEMA.fields
        if field.env_var not in README
    ]
    assert missing == []


def test_the_readme_says_records_turn_up_on_the_search_page() -> None:
    assert "/api/ui/record-search" in README and "search page" in README
