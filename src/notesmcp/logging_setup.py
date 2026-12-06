"""Root-logger + handler configuration for the process.

Call ``configure_logging()`` **once, from the process entry point**
(``notesmcp.entrypoint:main`` for the CLI, tests via a fixture). Library
code — everything under ``notesmcp.adapters``, ``notesmcp.aggregator``,
``notesmcp.cache``, ``notesmcp.core``, ``notesmcp.sources``,
``notesmcp.web`` — must NOT call this. Library
modules just emit via ``logging.getLogger(__name__)`` and let whoever
booted the process decide where records go.

Re-calls are safe: the handler this module installed last is replaced;
handlers other people added (e.g. pytest ``caplog``) survive.
"""

from __future__ import annotations

import atexit
import importlib.util
import json
import logging
import logging.handlers
import queue
import re
import sys
from pathlib import Path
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


_listener: logging.handlers.QueueListener | None = None


def stop_background_logging() -> None:
    """Flush and stop the background log writer, if one is running."""
    global _listener
    if _listener is not None:
        _listener.stop()
        _listener = None


QUIET_LOGGERS = ("notesmcp.adapters", "psycopg", "httpx", "httpcore")
PROVIDER_PACKAGE = "notesmcp.sources"


def _is_http_module(name: str) -> bool:
    return name in ("client", "_oauth") or name.endswith("_store")


def provider_http_loggers() -> tuple[str, ...]:
    """Logger names of each provider folder's HTTP modules, found without importing them."""
    package = importlib.util.find_spec(PROVIDER_PACKAGE)
    if package is None or not package.submodule_search_locations:
        return ()
    root = Path(package.submodule_search_locations[0])
    return tuple(
        sorted(
            f"{PROVIDER_PACKAGE}.{module.parent.name}.{module.stem}"
            for module in root.glob("*/*.py")
            if (module.parent / "__init__.py").is_file() and _is_http_module(module.stem)
        )
    )


def configure_logging(
    *, level: str = "INFO", fmt: Literal["text", "json"] = "text", background: bool = False
) -> None:
    """Configure root logger with text or JSON output on stderr.

    With ``background=True`` a worker thread does the writing, so a slow stderr (a busy disk, a full
    pipe) never holds a server's event loop. Filters run before the line is queued.
    """
    global _installed_handler, _listener
    root = logging.getLogger()
    # Remove only our previously installed handler, preserving any others (e.g. pytest caplog).
    if _installed_handler is not None and _installed_handler in root.handlers:
        root.removeHandler(_installed_handler)
    stop_background_logging()
    writer = logging.StreamHandler(sys.stderr)
    if fmt == "json":
        writer.setFormatter(_JsonFormatter())
    else:
        writer.setFormatter(_TextFormatter("%(asctime)s %(levelname)-7s %(name)s %(message)s"))
    handler: logging.Handler = writer
    if background:
        log_queue: queue.SimpleQueue[logging.LogRecord] = queue.SimpleQueue()
        handler = logging.handlers.QueueHandler(log_queue)
        _listener = logging.handlers.QueueListener(log_queue, writer)
        _listener.start()
        atexit.register(stop_background_logging)
    handler.addFilter(_RequestContext())
    handler.addFilter(_RedactSecrets())
    root.addHandler(handler)
    root.setLevel(level)
    _installed_handler = handler
    # Chatty HTTP and database loggers stay at WARNING unless DEBUG is asked for; a provider's
    # HTTP modules are found in its folder, so a new provider needs no entry here.
    wanted = logging.getLevelName(level)
    for name in (*QUIET_LOGGERS, *provider_http_loggers()):
        logging.getLogger(name).setLevel(
            logging.NOTSET if wanted <= logging.DEBUG else max(logging.WARNING, wanted)
        )
