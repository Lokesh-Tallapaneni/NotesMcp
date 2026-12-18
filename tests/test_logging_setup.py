import json
import logging
from pathlib import Path

import pytest

from notesmcp.logging_setup import configure_logging


def test_text_format_emits_message(caplog: pytest.LogCaptureFixture) -> None:
    configure_logging(level="INFO", fmt="text")
    logger = logging.getLogger("notesmcp.test")
    with caplog.at_level(logging.INFO, logger="notesmcp.test"):
        logger.info("hello", extra={"request_id": "abc"})
    assert any("hello" in r.message for r in caplog.records)


def test_json_format_includes_extra(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="json")
    logger = logging.getLogger("notesmcp.test2")
    logger.info("ping", extra={"request_id": "r1", "duration_ms": 12})
    out = capsys.readouterr().err  # logging defaults to stderr
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["message"] == "ping"
    assert payload["request_id"] == "r1"
    assert payload["duration_ms"] == 12


SECRET = "S3cretValue-abc_123"


def test_a_websocket_url_token_never_reaches_the_log(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="text")
    line = (
        f'127.0.0.1:62440 - "WebSocket /api/v1/messages/ws?token=nmcp_ab12cd34.{SECRET}" [accepted]'
    )
    logging.getLogger("uvicorn.error").info(line)
    err = capsys.readouterr().err
    assert SECRET not in err
    assert "/api/v1/messages/ws?token=***" in err


def test_a_key_in_a_json_log_is_redacted_too(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="json")
    logging.getLogger("notesmcp.test3").info("bad key nmcp_ab12cd34.%s refused", SECRET)
    err = capsys.readouterr().err
    assert SECRET not in err
    assert "nmcp_ab12cd34.***" in err


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("GET /x?a=1&token=abc&b=2", "GET /x?a=1&token=***&b=2"),
        ("GET /x?api_key=zzz", "GET /x?api_key=***"),
        ("GET /api/v1/items?limit=5", "GET /api/v1/items?limit=5"),
        ("nothing secret here", "nothing secret here"),
        ("key nmcp_pre.sec", "key nmcp_pre.***"),
        ("GET /search?q=salary+review&limit=5", "GET /search?q=[redacted]&limit=5"),
        ("GET /queries/search?text=my%20note", "GET /queries/search?text=[redacted]"),
        ("GET /api/v1/items?query_count=3", "GET /api/v1/items?query_count=3"),
    ],
)
def test_redaction_changes_only_secrets(text: str, expected: str) -> None:
    from notesmcp.logging_setup import redact_secrets

    assert redact_secrets(text) == expected


def test_the_text_format_keeps_the_structured_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="text")
    logging.getLogger("notesmcp.test4").info("synced", extra={"request_id": "r42", "backend": "gh"})
    line = capsys.readouterr().err.strip().splitlines()[-1]
    assert line.endswith("synced request_id=r42 backend=gh")


def test_a_text_line_without_extra_fields_is_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="text")
    logging.getLogger("notesmcp.test5").info("plain")
    line = capsys.readouterr().err.strip().splitlines()[-1]
    assert line.endswith("notesmcp.test5 plain")


def test_a_secret_in_a_structured_field_is_not_printed(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="text")
    logging.getLogger("notesmcp.test6").info("call", extra={"url": "/ws?token=nmcp_ab.SECRETXYZ"})
    err = capsys.readouterr().err
    assert "SECRETXYZ" not in err


def test_log_lines_written_while_serving_a_request_carry_its_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio

    from veloce import TestClient

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    configure_logging(level="INFO", fmt="text")
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    client.get("/api/v1/items/NOPE", headers={"X-Request-ID": "probe-42"})
    assert "request_id=probe-42" in capsys.readouterr().err


def test_each_request_writes_one_access_line_through_the_configured_handler(
    capsys: pytest.CaptureFixture[str],
) -> None:
    import asyncio
    import re

    from veloce import TestClient

    from notesmcp.web.app import create_app
    from tests.web.conftest import _build_aggregator

    access = logging.getLogger("veloce.access")
    for stray in list(access.handlers):
        access.removeHandler(stray)
    configure_logging(level="INFO", fmt="text")
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    client.get("/api/ui/nav/about", headers={"X-Request-ID": "probe-43"})
    err = capsys.readouterr().err
    assert access.handlers == []
    lines = [line for line in err.splitlines() if '"route":"/api/ui/nav/about"' in line]
    assert len(lines) == 1 and "veloce.access" in lines[0] and "request_id=probe-43" in lines[0]
    assert not re.search(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d - \{", err, re.M)


def test_lines_outside_a_request_have_no_request_id(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(level="INFO", fmt="text")
    logging.getLogger("notesmcp.test5").info("background work")
    assert "request_id" not in capsys.readouterr().err


def test_background_logging_writes_on_another_thread_and_keeps_the_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import threading

    from notesmcp.logging_setup import stop_background_logging

    writers: list[int] = []

    class _Sink(io.StringIO):
        def write(self, text: str) -> int:
            writers.append(threading.get_ident())
            return super().write(text)

    sink = _Sink()
    monkeypatch.setattr("sys.stderr", sink)
    configure_logging(level="INFO", fmt="text", background=True)
    logging.getLogger("notesmcp.test").info("hello bg", extra={"item_id": "i1"})
    stop_background_logging()  # flushes the queue
    assert "hello bg" in sink.getvalue() and "item_id=i1" in sink.getvalue()
    assert writers and threading.get_ident() not in writers


def test_background_logging_still_redacts_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from notesmcp.logging_setup import stop_background_logging

    sink = io.StringIO()
    monkeypatch.setattr("sys.stderr", sink)
    configure_logging(level="INFO", fmt="text", background=True)
    logging.getLogger("notesmcp.test").info("GET /ws?token=nmcp_abc.secret123 done")
    stop_background_logging()
    assert "secret123" not in sink.getvalue()


ADAPTER_MODULES = [
    "notesmcp.adapters.http_base",
    "notesmcp.sources.github.client",
    "notesmcp.sources.blob.s3_store",
    "notesmcp.sources.blob._oauth",
    "httpx",
]


@pytest.mark.parametrize("name", ADAPTER_MODULES)
def test_adapter_loggers_are_quieted_above_debug(name: str) -> None:
    configure_logging(level="INFO", fmt="text")
    assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING


@pytest.mark.parametrize("name", ADAPTER_MODULES)
def test_debug_reaches_the_adapters(name: str) -> None:
    configure_logging(level="DEBUG", fmt="text")
    assert logging.getLogger(name).getEffectiveLevel() == logging.DEBUG


def test_logging_setup_does_not_name_sources() -> None:
    import notesmcp.logging_setup as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    assert "SourceName" not in source


def test_every_provider_http_module_is_found_and_no_source_module() -> None:
    from notesmcp.logging_setup import provider_http_loggers

    found = provider_http_loggers()
    for provider in ("github", "notion", "azure", "todoist"):
        assert f"notesmcp.sources.{provider}.client" in found
    assert {"dropbox_store", "s3_store", "gdrive_store", "_oauth"} <= {
        n.rsplit(".", 1)[1] for n in found if ".blob." in n
    }
    assert not any(n.endswith((".source", ".spec")) for n in found)


def test_a_provider_source_keeps_its_info_lines() -> None:
    configure_logging(level="INFO", fmt="text")
    assert logging.getLogger("notesmcp.sources.github.source").getEffectiveLevel() == logging.INFO
