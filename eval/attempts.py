"""Repeat attempts for a question the provider refuses (decision 0011, amendment 1).

The app's provider chain reports only "bad request" for every 4xx, and the amendment is about
HTTP 400 alone. So the evaluation watches the responses itself, through the HTTP client that it
hands to build_llm. No app code changes.
"""

import time
from collections.abc import Callable

import httpx

ATTEMPTS = 3


class StatusLog:
    """The HTTP statuses the providers answered with since the last reset."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self.statuses: list[int] = []
        self.client = httpx.Client(transport=transport, event_hooks={"response": [self._seen]})

    def _seen(self, response: httpx.Response) -> None:
        self.statuses.append(response.status_code)

    def only_400(self) -> bool:
        """True if something failed and every failure was a 400."""
        failures = [s for s in self.statuses if s >= 400]
        return bool(failures) and all(s == 400 for s in failures)


def ask[R](
    once: Callable[[], R],
    log: StatusLog,
    *,
    is_degraded: Callable[[R], bool],
    as_rejected: Callable[[R], R],
    pause: float,
    attempts: int = ATTEMPTS,
) -> R:
    """Ask one question. Only a run of 400 rejections is repeated here and then given up on:
    any other failure stays degraded, to be asked again by a later run."""
    for attempt in range(1, attempts + 1):
        log.statuses.clear()
        result = once()
        if not is_degraded(result) or not log.only_400():
            return result
        if attempt < attempts:
            time.sleep(pause)
    return as_rejected(result)
