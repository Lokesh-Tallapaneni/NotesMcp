"""main requires only the "CI passed" check, so that job must wait for every other one."""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def test_the_summary_check_waits_for_every_other_job() -> None:
    jobs = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    names = set(re.findall(r"^  ([\w-]+):$", jobs, re.MULTILINE))
    summary = jobs.split("\n  ci-passed:\n", 1)[1]
    needs = re.search(r"^    needs: \[(.+)\]$", summary, re.MULTILINE)
    assert needs, "ci-passed names no jobs to wait for"
    assert set(needs[1].split(", ")) == names - {"ci-passed"}
    assert "\n    if: always()\n" in summary  # skipped would count as passed
