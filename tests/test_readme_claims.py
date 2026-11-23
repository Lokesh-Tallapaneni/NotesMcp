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
