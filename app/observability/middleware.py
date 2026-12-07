"""Give every request an id, return it in a header, and log one line when it ends.

Written as plain ASGI (not Starlette's BaseHTTPMiddleware) so the ContextVar set here is visible
to the endpoint and to the worker threads FastAPI runs it in.

A client may send its own X-Request-ID so one trace can span systems, but the value is only kept
when it is 8 to 64 letters, digits, dots, dashes or underscores. Anything else is replaced by a
new id: the id goes into log lines and database rows, so it must never carry odd characters.
"""

import logging
import re
import time
import uuid
from typing import Any

from app.observability import context

log = logging.getLogger(__name__)

HEADER = b"x-request-id"
_VALID = re.compile(r"[A-Za-z0-9._-]{8,64}")


def _request_id(scope: dict[str, Any]) -> str:
    for name, value in scope.get("headers", []):
        if name.lower() == HEADER:
            candidate = value.decode("latin-1")
            if _VALID.fullmatch(candidate):
                return candidate
            break
    return uuid.uuid4().hex


class RequestContextMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":  # lifespan and websocket messages pass straight through
            await self.app(scope, receive, send)
            return

        request_id = _request_id(scope)
        token = context.start(request_id)
        started = time.perf_counter()
        status = 500  # what is logged if the app raises before it answers

        async def send_with_id(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [h for h in message.get("headers", []) if h[0].lower() != HEADER]
                headers.append((HEADER, request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            path = scope.get("path", "")
            # The container's health check calls /health every few seconds. Not worth a line.
            level = logging.DEBUG if path == "/health" else logging.INFO
            log.log(
                level,
                "request",
                extra={
                    "method": scope.get("method"),
                    "path": path,
                    "status": status,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                },
            )
            context.end(token)