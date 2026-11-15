"""Root-logger + handler configuration for the process.

Call ``configure_logging()`` **once, from the process entry point**
(``notesmcp.entrypoint:main`` for the CLI, tests via a fixture). Library
code — everything under ``notesmcp.adapters``, ``notesmcp.aggregator``,
``notesmcp.cache``, ``notesmcp.core``, ``notesmcp.sources``,
``notesmcp.web``, ``notesmcp.mcp_server`` — must NOT call this. Library
modules just emit via ``logging.getLogger(__name__)`` and let whoever
booted the process decide where records go.

Re-calls are safe: the handler this module installed last is replaced;
handlers other people added (e.g. pytest ``caplog``) survive.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from typing import Literal

_RESERVED = {
    "asctime",
    "name",
    "msg",
    "args",
    "levelname",
    "levelno",
    "pathname",
    "filename",
    "module",
    "exc_info",
    "exc_text",
    "stack_info",
    "lineno",
    "funcName",
    "created",
    "msecs",
    "relativeCreated",
    "thread",
    "threadName",
    "processName",
    "process",
    "message",
    "taskName",
}

# An API key in a URL query (a WebSocket cannot send headers, so it passes ?token=) or written out.
_QUERY_SECRET = re.compile(r"(?i)([?&](?:token|api_key|apikey|key)=)[^&\s\"']+")
_KEY_SECRET = re.compile(r"(nmcp_[A-Za-z0-9_-]+\.)[A-Za-z0-9_-]+")
# Search and filter text in a URL query is the user's own words about their notes.
_QUERY_TEXT = re.compile(r"(?i)([?&](?:q|text|query|search|title)=)[^&\s\"']+")


def redact_secrets(text: str) -> str:
    """``text`` with API-key secrets and search text blanked; the key prefix stays in the log."""
    blanked = _QUERY_TEXT.sub(r"\g<1>[redacted]", _QUERY_SECRET.sub(r"\g<1>***", text))
    return _KEY_SECRET.sub(r"\g<1>***", blanked)


class _RedactSecrets(logging.Filter):
    """Keeps keys out of every log line, whichever library wrote it (uvicorn logs URLs)."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        cleaned = redact_secrets(message)
        if cleaned != message:
            record.msg, record.args = cleaned, None
        for key, value in list(record.__dict__.items()):
            if key not in _RESERVED and isinstance(value, str):
                setattr(record, key, redact_secrets(value))
        return True


class _RequestContext(logging.Filter):
    """Stamps the id of the request being served on every record written during it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if "request_id" not in record.__dict__:
            from notesmcp.security.scope import current_request_id

            request_id = current_request_id()
            if request_id:
                record.request_id = request_id
        return True


# Tracks the handler we installed so re-calls replace only our own handler.
_installed_handler: logging.Handler | None = None


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "ts": self.formatTime(record),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class _TextFormatter(logging.Formatter):
    """One readable line, with the structured ``extra`` fields (request_id, item_id...) after it."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record)
        extras = " ".join(
            f"{key}={value}"
            for key, value in record.__dict__.items()
            if key not in _RESERVED and not key.startswith("_")
        )
        return f"{line} {extras}" if extras else line


def configure_logging(*, level: str = "INFO", fmt: Literal["text", "json"] = "text") -> None:
    """Configure root logger with text or JSON output on stderr."""
    global _installed_handler
    root = logging.getLogger()
    # Remove only our previously installed handler, preserving any others (e.g. pytest caplog).
    if _installed_handler is not None and _installed_handler in root.handlers:
        root.removeHandler(_installed_handler)
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(_RequestContext())
    handler.addFilter(_RedactSecrets())
    if fmt == "json":
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(_TextFormatter("%(asctime)s %(levelname)-7s %(name)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(level)
    _installed_handler = handler
    # Derive adapter loggers from the SourceName enum + local-storage
    # backends. Adding a new source means adding one enum member, not
    # remembering to update this tuple.
    from notesmcp.core.models import SourceName

    _adapter_loggers = (
        *(f"notesmcp.adapters.{m.value}" for m in SourceName if m is not SourceName.LOCAL),
        "notesmcp.adapters.sqlite",
        "notesmcp.adapters.postgres",
        "notesmcp.adapters.blob",
    )
    quiet_loggers = (
        *_adapter_loggers,
        "psycopg",
        "psycopg.pool",
        "httpx",
        "httpcore",
    )
    for name in quiet_loggers:
        logging.getLogger(name).setLevel(max(logging.WARNING, logging.getLevelName(level)))
