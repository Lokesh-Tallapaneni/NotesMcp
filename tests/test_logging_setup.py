import json
import logging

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
