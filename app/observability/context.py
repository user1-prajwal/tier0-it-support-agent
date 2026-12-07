"""What is known about the request being handled, for log lines and database rows.

One request has one small dict: its request id, and later its user id and run id. The dict lives
in a ContextVar. FastAPI runs each synchronous dependency and endpoint in its own worker thread on
a COPY of the context, but the copy points at the SAME dict, so a field bound by the login
dependency is still there when the endpoint writes a log line. Outside a request (the background
sweeper, a script) there is no dict: bind() does nothing and the fields are simply absent.

Only identifiers go in here, never free text. That is what keeps log lines safe to keep.
"""

from contextvars import ContextVar, Token
from typing import Any

FIELDS = ("request_id", "user_id", "run_id")

_current: ContextVar[dict[str, Any] | None] = ContextVar("tier0_request", default=None)


def start(request_id: str) -> Token:
    """Begin a request. Keep the token and give it to end()."""
    return _current.set({"request_id": request_id})


def end(token: Token) -> None:
    _current.reset(token)


def bind(**fields: Any) -> None:
    """Add user_id or run_id to the current request. A name that is not listed is a mistake."""
    unknown = set(fields) - set(FIELDS)
    if unknown:
        raise ValueError(f"not a request field: {sorted(unknown)}")
    current = _current.get()
    if current is not None:
        current.update(fields)


def snapshot() -> dict[str, Any]:
    current = _current.get()
    return dict(current) if current is not None else {}


def current_request_id() -> str | None:
    current = _current.get()
    return current.get("request_id") if current is not None else None