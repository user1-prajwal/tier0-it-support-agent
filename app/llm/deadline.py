"""Keeps an LLM call inside what is left of a run's time budget (BRIEF section 10).

Knows nothing about runs: the caller says how much time is left. A call is refused rather than
started when less than MIN_CALL_SECONDS remain, and an allowed call may not take longer than
what is left. Refusing raises AllProvidersFailed, the same error as a real provider outage, so
the answer layer falls back to degraded mode through the path it already has.
"""

from collections.abc import Callable

from app.llm.client import LLMClient, LLMResult, Message
from app.llm.fallback import AllProvidersFailed

MIN_CALL_SECONDS = 2.0


class DeadlineLLM:
    def __init__(
        self,
        inner: LLMClient,
        time_left: Callable[[], float],
        *,
        min_seconds: float = MIN_CALL_SECONDS,
    ) -> None:
        self._inner, self._time_left, self._min = inner, time_left, min_seconds
        self.provider = inner.provider
        self.model = inner.model
        self.trust_class = inner.trust_class

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        left = self._time_left()
        if left < self._min:
            raise AllProvidersFailed(["run deadline reached"])
        budget = left if timeout is None else min(timeout, left)
        return self._inner.chat(
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=budget,
        )