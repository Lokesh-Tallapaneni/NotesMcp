"""Every server route the web client calls is named in static/api.js and nowhere else."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
API_FILE = "api.js"


def _client_files() -> list[Path]:
    return sorted([*(WEB / "static").glob("*.js"), *(WEB / "templates").rglob("*.html")])


def test_api_js_exists_and_is_loaded_right_after_ds_js() -> None:
    shell = (WEB / "templates" / "shell.html").read_text(encoding="utf-8")
    ds = shell.index("/static/ds.js")
    api = shell.index("/static/api.js")
    assert shell[ds:api].count("<script") == 1, "api.js must be the script right after ds.js"


def test_the_api_path_prefix_appears_only_in_api_js() -> None:
    offenders = {
        path.relative_to(WEB).as_posix(): path.read_text(encoding="utf-8").count("/api/v1/")
        for path in _client_files()
        if path.name != API_FILE and "/api/v1/" in path.read_text(encoding="utf-8")
    }
    assert offenders == {}


def test_api_js_names_every_route_in_one_place() -> None:
    text = (WEB / "static" / API_FILE).read_text(encoding="utf-8")
    assert text.count("/api/v1") >= 1
