"""Provider names in shared code may only go down.

Pattern (case-insensitive, whole word):
    \\b(?:github|notion|azure|todoist|dropbox|gdrive|s3)\\b

Files: every .py, .js and .html file under src/notesmcp/{core, aggregator, cache, services,
web, security, credentials, agents, operations} plus src/notesmcp/{config, bootstrap,
logging_setup, mcp_surface}.py. Not counted: sources/, adapters/, any migrations directory,
vendored or minified web files. The count is matches, not lines.

The baseline (provider_name_baseline.json) maps each file to its count. A higher count or a
new file with hits fails; a lower count passes and prints a hint. UPDATE_PROVIDER_BASELINE=1
rewrites the baseline but refuses to raise any number.
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "notesmcp"
BASELINE = Path(__file__).with_name("provider_name_baseline.json")

PROVIDER_PATTERN = re.compile(
    r"\b(?:github|notion|azure|todoist|dropbox|gdrive|s3)\b", re.IGNORECASE
)
SHARED_DIRS = (
    "core",
    "aggregator",
    "cache",
    "services",
    "web",
    "security",
    "credentials",
    "agents",
    "operations",
    "providers",
)
SHARED_FILES = ("config.py", "bootstrap.py", "logging_setup.py", "mcp_surface.py")
LANGUAGES = {".py": "python", ".js": "js", ".html": "html"}
EXCLUDED_PARTS = {"migrations", "vendor", "__pycache__"}


def _is_counted(path: Path) -> bool:
    if path.suffix not in LANGUAGES or path.name.endswith(".min.js"):
        return False
    return not EXCLUDED_PARTS & set(path.relative_to(PACKAGE).parts)


def _shared_files() -> list[Path]:
    files = [PACKAGE / name for name in SHARED_FILES]
    for directory in SHARED_DIRS:
        files.extend(p for p in (PACKAGE / directory).rglob("*") if p.is_file())
    return sorted(p for p in files if _is_counted(p))


def _current_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in _shared_files():
        hits = len(PROVIDER_PATTERN.findall(path.read_text(encoding="utf-8")))
        if hits:
            counts[path.relative_to(PACKAGE).as_posix()] = hits
    return counts


def _totals(counts: dict[str, int]) -> dict[str, dict[str, int]]:
    by_dir: Counter[str] = Counter()
    by_language: Counter[str] = Counter()
    for rel, hits in counts.items():
        by_dir[rel.split("/", 1)[0] if "/" in rel else rel] += hits
        by_language[LANGUAGES[Path(rel).suffix]] += hits
    return {
        "all": {"hits": sum(counts.values()), "files": len(counts)},
        "by_directory": dict(sorted(by_dir.items())),
        "by_language": dict(sorted(by_language.items())),
    }


def _load_baseline() -> dict[str, int]:
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    files: dict[str, int] = data["files"]
    return files


def _write_baseline(counts: dict[str, int]) -> None:
    data = {"pattern": PROVIDER_PATTERN.pattern, "totals": _totals(counts), "files": counts}
    BASELINE.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def _rises(current: dict[str, int], baseline: dict[str, int]) -> dict[str, tuple[int, int]]:
    return {
        rel: (baseline.get(rel, 0), hits)
        for rel, hits in current.items()
        if hits > baseline.get(rel, 0)
    }


def test_provider_names_in_shared_code_do_not_rise() -> None:
    current = _current_counts()
    baseline = _load_baseline()
    rises = _rises(current, baseline)
    report = json.dumps(_totals(current), indent=2)
    assert not rises, (
        "provider names rose in shared code (file: baseline -> now): "
        + ", ".join(f"{rel}: {old} -> {new}" for rel, (old, new) in sorted(rises.items()))
        + f"\nmove the provider-specific code into its source package.\ntotals now:\n{report}"
    )
    if os.environ.get("UPDATE_PROVIDER_BASELINE") == "1":
        _write_baseline(current)
        return
    falls = {rel: hits for rel, hits in baseline.items() if current.get(rel, 0) < hits}
    if falls:
        print(
            f"provider names fell in {len(falls)} file(s); "
            "run with UPDATE_PROVIDER_BASELINE=1 to lower the baseline"
        )
    print(f"provider-name totals:\n{report}")


def test_the_baseline_totals_match_its_files() -> None:
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert data["pattern"] == PROVIDER_PATTERN.pattern
    assert data["totals"] == _totals(data["files"])


def test_the_counted_file_set_covers_python_js_and_html() -> None:
    languages = {LANGUAGES[p.suffix] for p in _shared_files()}
    assert languages == {"python", "js", "html"}
