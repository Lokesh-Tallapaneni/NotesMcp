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
import sys
from typing import Literal

_RESERVED = {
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


def configure_logging(*, level: str = "INFO", fmt: Literal["text", "json"] = "text") -> None:
    """Configure root logger with text or JSON output on stderr."""
    global _installed_handler
    root = logging.getLogger()
    # Remove only our previously installed handler, preserving any others (e.g. pytest caplog).
    if _installed_handler is not None and _installed_handler in root.handlers:
        root.removeHandler(_installed_handler)
    handler = logging.StreamHandler(sys.stderr)
    if fmt == "json":
        handler.setFormatter(_JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s %(message)s"))
    root.addHandler(handler)
    root.setLevel(level)
    _installed_handler = handler
    # F7: derive adapter loggers from the SourceName enum + local-storage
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
