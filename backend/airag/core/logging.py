"""Structured JSON logging with secret redaction and bounded retention."""

from __future__ import annotations

import collections
import json
import logging
import logging.handlers
import sys
import time
from pathlib import Path
from typing import Any

from .redaction import redact

_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        red, n = redact(msg)
        if n:
            record.msg, record.args = red, ()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": round(record.created, 3),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _RESERVED and not k.startswith("_"):
                out[k] = v if isinstance(v, str | int | float | bool | type(None)) else str(v)
        if record.exc_info:
            out["exc"] = redact(self.formatException(record.exc_info))[0][-4000:]
        return json.dumps(out, ensure_ascii=False)


class RecentErrors(logging.Handler):
    """Keeps the last N warnings/errors in memory for the admin dashboard."""

    def __init__(self, capacity: int = 200) -> None:
        super().__init__(level=logging.WARNING)
        self.records: collections.deque[dict[str, Any]] = collections.deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = redact(record.getMessage())[0][:500]
        except Exception:  # noqa: BLE001
            msg = "<unformattable>"
        self.records.append({"ts": record.created, "level": record.levelname, "logger": record.name, "msg": msg})


RECENT_ERRORS = RecentErrors()


def setup_logging(level: str = "INFO", json_format: bool = True, log_file: str = "",
                  retention_days: int = 14) -> None:
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_airag", False):
            root.removeHandler(h)
    root.setLevel(level.upper())
    fmt: logging.Formatter = JsonFormatter() if json_format else logging.Formatter(
        "%(asctime)s %(levelname)s %(name)s: %(message)s")
    handlers: list[logging.Handler] = []
    sh = logging.StreamHandler(sys.stderr)
    handlers.append(sh)
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.TimedRotatingFileHandler(log_file, when="midnight", backupCount=max(1, retention_days),
                                                       encoding="utf-8", utc=True)
        handlers.append(fh)
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(RedactingFilter())
        h._airag = True  # type: ignore[attr-defined]
        root.addHandler(h)
    RECENT_ERRORS._airag = True  # type: ignore[attr-defined]
    if RECENT_ERRORS not in root.handlers:
        root.addHandler(RECENT_ERRORS)
    logging.Formatter.converter = time.gmtime
    # uvicorn access logs include full paths; keep them but at WARNING by default.
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
