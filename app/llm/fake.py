"""A scripted stand-in for a provider. Every automated test uses this, never a real model.

Each script entry is a reply text, an exception to raise, or a function from the messages to
either. A call with nothing left in the script raises AssertionError: an unexpected LLM call
(for example during a replayed request) must fail a test, never be answered quietly.
"""

from collections.abc import Callable

from app.llm.client import LLMResult, Message

Step = str | Exception | Callable[[list[Message]], "str | Exception"]


class FakeLLM:
    provider = "fake"
    model = "fake"
    trust_class = "local"  # nothing leaves the process

    def __init__(self, script: list[Step]) -> None:
        self._script = list(script)
        self.calls: list[dict] = []  # everything the code sent, for payload assertions

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        self.calls.append(
            {
                "messages": messages,
                "json_mode": json_mode,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "timeout": timeout,
            }
        )
        if not self._script:
            raise AssertionError("FakeLLM was called more often than it has scripted replies")
        step = self._script.pop(0)
        if callable(step):
            step = step(messages)
        if isinstance(step, Exception):
            raise step
        tokens_in = sum(len(m["content"]) for m in messages) // 4  # rough, for tests only
        return LLMResult(step, tokens_in, len(step) // 4, 0.0, self.provider, self.model)