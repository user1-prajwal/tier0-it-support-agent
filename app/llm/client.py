"""The only thing the rest of the code knows about language models.

Nothing here knows about users, documents or tools.
"""

from dataclasses import dataclass
from typing import Literal, NotRequired, Protocol, TypedDict

TrustClass = Literal["local", "external", "external_may_train"]


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str
    # True only for text the user typed. The privacy boundary redacts these for external
    # providers. It is never sent to a provider (the adapter strips it).
    user_authored: NotRequired[bool]


@dataclass(frozen=True)
class LLMResult:
    text: str
    tokens_in: int
    tokens_out: int
    latency_ms: float
    provider: str
    model: str
    cached: bool = False


class LLMError(Exception):
    """Base class for everything a provider call can raise."""


class RateLimited(LLMError):
    """HTTP 429. retry_after is the provider's requested wait in seconds, or None."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ProviderDown(LLMError):
    """Timeout, refused connection, HTTP 5xx or an unreadable reply: try another provider."""


class BadRequest(LLMError):
    """A client-side HTTP error (400, 401, 403 ...). Repeating the same request will not help."""


class Chat(Protocol):
    """Anything you can send messages to: one client, a provider chain, or a wrapper."""

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult: ...


class LLMClient(Protocol):
    """One real provider: it also says who it is, which the privacy layer needs."""

    provider: str
    model: str
    trust_class: TrustClass

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,  # seconds for this one attempt. None = the client default
    ) -> LLMResult: ...