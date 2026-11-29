"""One adapter for every provider that speaks the OpenAI-style chat-completions format.

'OpenAI-compatible' names the request format only. No OpenAI account is involved.
Provider differences (the name of the token-limit field, extra parameters such as a
reasoning effort) are constructor settings, not code.
"""

import time

import httpx

from app.llm.client import BadRequest, LLMResult, Message, ProviderDown, RateLimited, TrustClass

_ERROR_TEXT_LIMIT = 200


class OpenAICompatClient:
    def __init__(
        self,
        base_url: str,
        api_key: str | None,
        model: str,
        *,
        provider: str = "openai-compatible",
        trust_class: TrustClass = "external",
        connect_timeout: float = 5.0,
        read_timeout: float = 20.0,
        max_tokens_field: str = "max_tokens",
        extra_params: dict | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.provider = provider
        self.model = model
        self.trust_class = trust_class
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._connect_timeout = connect_timeout
        self._read_timeout = read_timeout
        self._max_tokens_field = max_tokens_field
        self._extra_params = dict(extra_params or {})
        self._http = http_client or httpx.Client()

    def chat(
        self,
        messages: list[Message],
        *,
        json_mode: bool = False,
        max_tokens: int = 600,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> LLMResult:
        payload = {
            **self._extra_params,
            "model": self.model,
            "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
            # "messages": messages,
            self._max_tokens_field: max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        read = self._read_timeout if timeout is None else timeout

        started = time.perf_counter()
        try:
            response = self._http.post(
                self._url,
                json=payload,
                headers=headers,
                timeout=httpx.Timeout(read, connect=min(self._connect_timeout, read)),
            )
        except httpx.TransportError as exc:  # timeouts, refused connections, DNS failures
            raise ProviderDown(f"{self.provider}: {type(exc).__name__}") from exc
        latency_ms = (time.perf_counter() - started) * 1000

        if response.status_code == 429:
            raise RateLimited(f"{self.provider}: rate limited", _retry_after(response))
        if response.status_code >= 500:
            raise ProviderDown(f"{self.provider}: HTTP {response.status_code}")
        if response.status_code >= 400:
            detail = _error_detail(response)
            raise BadRequest(f"{self.provider}: HTTP {response.status_code}{detail}")
        if not response.is_success:
            raise ProviderDown(f"{self.provider}: unexpected HTTP {response.status_code}")

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            usage = body.get("usage") or {}
            tokens_in = int(usage.get("prompt_tokens", 0))
            tokens_out = int(usage.get("completion_tokens", 0))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderDown(f"{self.provider}: unexpected reply format") from exc

        # content can be empty or null, for example when a reasoning model used up its token
        # budget. That is not a transport error: the answer layer handles an unusable reply.
        return LLMResult(content or "", tokens_in, tokens_out, latency_ms, self.provider,self.model)


def _retry_after(response: httpx.Response) -> float | None:
    """Seconds from a Retry-After header. A date, a missing or a negative value gives None."""
    value = response.headers.get("retry-after")
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


def _error_detail(response: httpx.Response) -> str:
    """The provider's own error message, shortened. Never the request, never a header."""
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return ""
    return f": {str(message)[:_ERROR_TEXT_LIMIT]}"