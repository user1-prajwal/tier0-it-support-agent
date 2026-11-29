
"""The privacy boundary: which providers may be called, and what may leave the machine.

Trust classes (see the build brief, section 10):
    local               runs on this machine. May receive anything.
    external            a third party. Assume it may log what it receives.
    external_may_train  a third party whose own terms say content may be used
                        to train models. Removed from the chain unless
                        ALLOW_TRAINING_PROVIDERS is true.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from app.llm.client import LLMClient, LLMResult, Message, TrustClass
from app.llm.redact import redact

logger = logging.getLogger(__name__)


def question_message(text: str) -> Message:
    """Mark the actual text typed by the user."""
    return {"role": "user", "content": text, "user_authored": True}


class RedactingLLM:
    """Redacts user-authored messages before sending them to non-local providers."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner
        self.provider = inner.provider
        self.model = inner.model
        self.trust_class: TrustClass = inner.trust_class

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        if self.trust_class != "local":
            messages = [
                {**m, "content": redact(m["content"])} if m.get("user_authored") else m
                for m in messages
            ]

        return self._inner.chat(
            messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
            timeout=timeout,
        )


@dataclass(frozen=True)
class ProviderPlan:
    chain: list[LLMClient]  # usable providers, in configured order, each wrapped
    dropped: list[tuple[str, str]]  # (provider, reason it was left out)


def plan_providers(
    clients: Sequence[LLMClient], *, local_only: bool, allow_training: bool
) -> ProviderPlan:
    """Decide once, at startup, which providers can ever receive a request."""
    chain: list[LLMClient] = []
    dropped: list[tuple[str, str]] = []

    for client in clients:
        if local_only and client.trust_class != "local":
            reason = "LLM_LOCAL_ONLY is true, so only local providers may be called"
        elif client.trust_class == "external_may_train" and not allow_training:
            reason = (
                "its terms allow training on requests and ALLOW_TRAINING_PROVIDERS is false"
            )
        else:
            chain.append(RedactingLLM(client))
            continue

        dropped.append((client.provider, reason))
        logger.warning("LLM provider %s is not used: %s", client.provider, reason)

    return ProviderPlan(chain, dropped)
