"""Log lines as JSON, in the form Cloud Logging understands, or as plain text for a terminal."""

from __future__ import annotations

import json
import logging
import sys
from typing import Any, Final

# What every record has. Anything else was passed as "extra". The last one comes from uvicorn.
STANDARD: Final = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "color_message",
}


def extra_of(record: logging.LogRecord) -> dict[str, Any]:
    return {key: value for key, value in vars(record).items() if key not in STANDARD}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            **extra_of(record),
        }
        if record.exc_info:
            line["message"] += "\n" + self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        extra = " ".join(f"{key}={value}" for key, value in extra_of(record).items())
        return f"{super().format(record)} {extra}".rstrip()


def configure(as_json: bool) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter() if as_json else TextFormatter("%(asctime)s %(levelname)s %(message)s")
    )
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # Every request of the client would be a line, and Cloud Run logs the incoming ones itself.
    logging.getLogger("httpx").setLevel(logging.WARNING)
