"""One JSON object per log line (BRIEF section 13).

Only the fields listed in LOGGED are ever written. A log call cannot add a question, a prompt or
a document by passing it as `extra`, and an exception is logged by its type only (its message
could hold what the user typed). The request context (request id, user id, run id) is added to
every line automatically. json.dumps escapes newlines, so text in a message cannot forge a
second log line.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import IO

from app.observability.context import snapshot

# The BRIEF's field list, plus what the request line needs (method, path, status).
LOGGED = (
    "request_id",
    "user_id",
    "run_id",
    "step",
    "provider",
    "model",
    "latency_ms",
    "tokens_in",
    "tokens_out",
    "method",
    "path",
    "status",
)
_OURS = "_tier0_json_handler"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = snapshot()  # a field passed explicitly in `extra` wins over the context
        for name in LOGGED:
            value = getattr(record, name, fields.get(name))
            if value is not None:
                entry[name] = value
        if record.exc_info and record.exc_info[0] is not None:
            entry["exc_type"] = record.exc_info[0].__name__
        return json.dumps(entry, default=str)


def configure_logging(level: str = "INFO", *, stream: IO[str] | None = None) -> None:
    """Send every log line, ours and uvicorn's, to one JSON handler on the root logger.

    Safe to call twice: it replaces its own handler and leaves anyone else's alone.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _OURS, False):
            root.removeHandler(handler)
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    setattr(handler, _OURS, True)
    root.addHandler(handler)
    root.setLevel(level)

    # uvicorn installs its own plain-text handlers. Hand its messages to the root handler, and
    # turn off its access log: the request middleware writes a richer one.
    for name in ("uvicorn", "uvicorn.error"):
        quiet = logging.getLogger(name)
        quiet.handlers.clear()
        quiet.propagate = True
    logging.getLogger("uvicorn.access").disabled = True