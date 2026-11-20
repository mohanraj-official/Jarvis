"""Structured logging (FR-FND-005).

- File: JSON lines at ``<logs>/jarvis.log``, rotating 10 MB x 5.
- Console: concise human-readable lines (optional).
- Every record passes through :class:`RedactionFilter`.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jarvis.core.redact import REDACTED, is_sensitive_key, redact, redact_text

_STD_ATTRS = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message", "asctime"}
_configured_lock = threading.Lock()
_handlers: list[logging.Handler] = []


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        record.msg = redact_text(message)
        record.args = None
        for key, value in list(record.__dict__.items()):
            if key not in _STD_ATTRS:
                # the key matters too: extra={"password": "..."} (found by the Phase 16 scan)
                record.__dict__[key] = REDACTED if is_sensitive_key(key) else redact(value)
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "thread": record.threadName,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exc"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(entry, default=str, ensure_ascii=False)


def setup_logging(
    log_file: Path,
    level: str = "INFO",
    *,
    console: bool = True,
    max_bytes: int = 10 * 1024 * 1024,
    backups: int = 5,
) -> None:
    """Configure the ``jarvis`` logger hierarchy. Safe to call more than once."""
    with _configured_lock:
        root = logging.getLogger("jarvis")
        for h in _handlers:
            root.removeHandler(h)
            h.close()
        _handlers.clear()

        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=max_bytes, backupCount=backups, encoding="utf-8", delay=True
        )
        file_handler.setFormatter(JsonFormatter())
        file_handler.addFilter(RedactionFilter())
        _handlers.append(file_handler)

        if console and sys.stderr is not None:  # a windowed packaged build has no console
            console_handler = logging.StreamHandler(sys.stderr)
            console_handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")
            )
            console_handler.addFilter(RedactionFilter())
            console_handler.setLevel(max(logging.getLevelName(level), logging.INFO))
            _handlers.append(console_handler)

        for h in _handlers:
            root.addHandler(h)
        root.setLevel(level)
        root.propagate = False


def shutdown_logging() -> None:
    with _configured_lock:
        root = logging.getLogger("jarvis")
        for h in _handlers:
            h.flush()
            root.removeHandler(h)
            h.close()
        _handlers.clear()
