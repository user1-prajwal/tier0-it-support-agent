"""Try providers in order, inside one total time budget.

Why a total deadline: a chat request has a human waiting. Without one, a slow first provider
plus retries plus a slow second provider can add up to minutes. Every attempt is given only
the time that is left, so the whole call is bounded by `deadline_s`.

Per failure type:
- RateLimited: wait the provider's Retry-After only if it is short (<= max_retry_wait_s) and
  fits in the remaining budget, then retry the same provider. Otherwise move on. No Retry-After
  header means we do not guess: move on.
- ProviderDown: jittered exponential backoff, a bounded number of retries, then move on.
- BadRequest: our payload was refused. Retrying the same provider cannot help, but a different
  provider has different quirks, so the next one still gets a turn.
Anything that is not an LLMError (a bug, a failed test assertion) is NOT caught.
"""

import logging
import random
import time
from collections.abc import Callable, Sequence

from app.llm.client import (
    BadRequest,
    LLMClient,
    LLMError,
    LLMResult,
    Message,
    ProviderDown,
    RateLimited,
)

log = logging.getLogger(__name__)


class AllProvidersFailed(LLMError):
    """Every provider failed or the budget ran out. `attempts` says why, in order."""

    def __init__(self, attempts: list[str]):
        super().__init__("; ".join(attempts) if attempts else "no provider answered")
        self.attempts = attempts


class FallbackLLM:
    def __init__(
        self,
        chain: Sequence[LLMClient],
        *,
        deadline_s: float = 20.0,
        call_timeout_s: float = 10.0,
        max_retry_wait_s: float = 5.0,
        backoff_base_s: float = 0.5,
        retries_per_provider: int = 1,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[float], float] = lambda cap: random.uniform(0, cap),
    ) -> None:
        if not chain:
            raise ValueError("FallbackLLM needs at least one provider")
        self._chain = list(chain)
        self._deadline_s = deadline_s
        self._call_timeout_s = call_timeout_s
        self._max_retry_wait_s = max_retry_wait_s
        self._backoff_base_s = backoff_base_s
        self._retries = retries_per_provider
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        start = self._clock()
        budget = self._deadline_s if timeout is None else min(timeout, self._deadline_s)
        failures: list[str] = []

        def time_left() -> float:
            return budget - (self._clock() - start)

        for client in self._chain:
            who = f"{client.provider}/{client.model}"
            for attempt in range(self._retries + 1):
                remaining = time_left()
                if remaining <= 0:
                    failures.append("deadline exhausted")
                    raise AllProvidersFailed(failures)
                try:
                    return client.chat(
                        messages,
                        json_mode=json_mode,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        timeout=min(self._call_timeout_s, remaining),
                    )
                except RateLimited as exc:
                    failures.append(f"{who}: rate limited")
                    wait = getattr(exc, "retry_after", None)
                    # Re-read the clock: the failed call itself used up part of the budget.
                    fits = (
                        wait is not None and wait <= self._max_retry_wait_s and wait < time_left()
                    )
                    if attempt < self._retries and fits:
                        log.info("llm rate limited provider=%s wait=%.1fs", who, wait)
                        self._sleep(wait)
                        continue
                    break
                except ProviderDown:
                    failures.append(f"{who}: unavailable")
                    if attempt < self._retries:
                        delay = self._jitter(self._backoff_base_s * (2**attempt))
                        if delay < time_left():
                            log.info("llm unavailable provider=%s backoff=%.2fs", who, delay)
                            self._sleep(delay)
                            continue
                    break
                except BadRequest:
                    failures.append(f"{who}: bad request")
                    log.warning("llm bad request provider=%s", who)
                    break

        raise AllProvidersFailed(failures)