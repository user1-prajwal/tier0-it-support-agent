"""A cache in front of any LLMClient, for answer-generation calls only (BRIEF section 10).

This module knows nothing about users or documents. The caller passes `scope`, an opaque string
that is part of the cache key (the orchestrator passes the asking user's id there), so a stored
reply is only ever replayed to the same scope for an identical call.

What is stored is the reply text and the model name, never the prompt. Only temperature-0 calls
are cached. Which calls get a CachedLLM at all is decided by the caller: intent, query-rewrite,
repair and action-planning calls are simply never given one.
"""

import hashlib
import json
import logging
import time
from typing import Any, Literal, Protocol

from app.llm.client import LLMClient, LLMResult, Message

logger = logging.getLogger(__name__)

CacheMode = Literal["off", "answers", "eval_only"]


class CacheStore(Protocol):
    def get(self, key: str) -> dict[str, Any] | None: ...

    def put(self, key: str, namespace: str, response: dict[str, Any], ttl_seconds: int) -> None: ...


def cache_key(
    *,
    namespace: str,
    scope: str,
    model_id: str,
    messages: list[Message],
    json_mode: bool,
    max_tokens: int,
    temperature: float,
) -> str:
    """sha256 of everything that can change the reply. JSON keeps the parts unambiguous."""
    material = {
        "namespace": namespace,
        "scope": scope,
        "model": model_id,
        "messages": messages,
        "params": {"json_mode": json_mode, "max_tokens": max_tokens, "temperature": temperature},
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _worth_caching(text: str, json_mode: bool) -> bool:
    """Do not pin a bad reply for the whole TTL: empty, or not JSON when JSON was requested."""
    if not text.strip():
        return False
    if json_mode:
        try:
            return isinstance(json.loads(text), dict)
        except ValueError:
            return False
    return True


class CachedLLM:
    def __init__(
        self,
        inner: LLMClient,
        store: CacheStore,
        *,
        namespace: str,
        scope: str,
        model_id: str,
        ttl_seconds: int,
    ) -> None:
        self._inner, self._store = inner, store
        self._namespace, self._scope = namespace, scope
        self._model_id, self._ttl = model_id, ttl_seconds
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
        def ask() -> LLMResult:
            return self._inner.chat(
                messages,
                json_mode=json_mode,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout=timeout,
            )

        if temperature != 0.0:
            return ask()  # a non-deterministic reply is never cached

        key = cache_key(
            namespace=self._namespace,
            scope=self._scope,
            model_id=self._model_id,
            messages=messages,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        started = time.perf_counter()
        hit = self._safely(lambda: self._store.get(key))
        if hit is not None:
            # No tokens were spent now, and nothing left the machine: say so honestly.
            latency_ms = (time.perf_counter() - started) * 1000
            return LLMResult(hit["text"], 0, 0, latency_ms, "cache", hit["model"], cached=True)

        result = ask()  # a failure raises from here and is therefore never stored
        if _worth_caching(result.text, json_mode):
            stored = {"text": result.text, "model": result.model}
            self._safely(lambda: self._store.put(key, self._namespace, stored, self._ttl))
        return result

    @staticmethod
    def _safely(action):
        """A broken cache must never break an answer: log the error type only and go on."""
        try:
            return action()
        except Exception as exc:
            logger.warning("llm cache unavailable: %s", type(exc).__name__)
            return None


def maybe_cached(
    inner: LLMClient,
    store: CacheStore,
    *,
    mode: CacheMode,
    namespace: str,
    scope: str,
    model_id: str,
    ttl_seconds: int,
) -> LLMClient:
    """Apply the LLM_CACHE setting: off, answers (live and eval), or eval_only."""
    if mode == "off" or (mode == "eval_only" and namespace != "eval"):
        return inner
    return CachedLLM(
        inner, store, namespace=namespace, scope=scope, model_id=model_id, ttl_seconds=ttl_seconds
    )