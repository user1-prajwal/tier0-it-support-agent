"""Build the provider chain from settings (BRIEF section 10): clients, privacy plan, fallback.

Nothing here makes a network call. A bad configuration raises LLMConfigError at build time, so
the app answers "not configured" instead of failing at the first user question.
"""

from dataclasses import dataclass

import httpx

from app.config import Settings
from app.llm.client import LLMClient
from app.llm.fallback import FallbackLLM
from app.llm.openai_compat import OpenAICompatClient
from app.llm.privacy import plan_providers


class LLMConfigError(Exception):
    """The settings cannot produce a usable provider chain. The message never holds a secret."""


@dataclass(frozen=True)
class LLMStack:
    llm: FallbackLLM
    trust_classes: dict[str, str]  # provider name -> trust class, for run_steps
    model_id: str  # names the chain: it is part of the cache key, so a new chain means new keys
    dropped: list[tuple[str, str]]  # providers left out by the privacy rules, with the reason
    run_deadline_s: float


def _groq(s: Settings, http_client: httpx.Client | None) -> LLMClient:
    if s.groq_api_key is None:
        raise LLMConfigError("GROQ_API_KEY is not set (put it in .env, never in code)")
    # gpt-oss models are reasoning models: keep the hidden reasoning short and out of the reply.
    reasoning = {"reasoning_effort": s.groq_reasoning_effort, "include_reasoning": False}
    return OpenAICompatClient(
        s.groq_base_url,
        s.groq_api_key.get_secret_value(),
        s.groq_model,
        provider="groq",
        trust_class="external",
        connect_timeout=s.llm_connect_timeout_seconds,
        read_timeout=s.llm_read_timeout_seconds,
        max_tokens_field="max_completion_tokens",
        extra_params=reasoning if s.groq_model.startswith("openai/gpt-oss") else None,
        http_client=http_client,
    )


def _gemini(s: Settings, http_client: httpx.Client | None) -> LLMClient:
    if s.gemini_api_key is None:
        raise LLMConfigError("GEMINI_API_KEY is not set (put it in .env, never in code)")
    if not s.gemini_model:
        raise LLMConfigError("GEMINI_MODEL is not set (pick a name from Google AI Studio's list)")
    # Thinking tokens can eat the answer's token budget, so the effort can be lowered here.
    effort = {"reasoning_effort": s.gemini_reasoning_effort} if s.gemini_reasoning_effort else None
    return OpenAICompatClient(
        s.gemini_base_url,
        s.gemini_api_key.get_secret_value(),
        s.gemini_model,
        provider="gemini",
        trust_class="external_may_train",  # plan_providers drops it unless training is allowed
        connect_timeout=s.llm_connect_timeout_seconds,
        read_timeout=s.llm_read_timeout_seconds,
        extra_params=effort,
        http_client=http_client,
    )

def _ollama(s: Settings, http_client: httpx.Client | None) -> LLMClient:
    if not s.ollama_model:
        raise LLMConfigError("OLLAMA_MODEL is not set (use a model name from `ollama list`)")
    return OpenAICompatClient(
        s.ollama_base_url,
        None,  # a local server needs no key
        s.ollama_model,
        provider="ollama",
        trust_class="local",
        connect_timeout=s.llm_connect_timeout_seconds,
        read_timeout=s.llm_local_read_timeout_seconds,  # a laptop CPU is slow
        http_client=http_client,
    )


def build_llm(settings: Settings, *, http_client: httpx.Client | None = None) -> LLMStack:
    names = [settings.llm_provider, *(n.strip() for n in settings.llm_fallbacks.split(","))]
    names = list(dict.fromkeys(n for n in names if n))  # in order, no repeats, no blanks

    makers = {"groq": _groq, "gemini": _gemini, "ollama": _ollama}
    clients: list[LLMClient] = []
    for name in names:
        if name == "fake":
            raise LLMConfigError("LLM_PROVIDER=fake means no real model is configured")
        if name not in makers:
            raise LLMConfigError(f"provider {name!r} is not built in this project yet")
        clients.append(makers[name](settings, http_client))

    plan = plan_providers(
        clients,
        local_only=settings.llm_local_only,
        allow_training=settings.allow_training_providers,
    )
    if not plan.chain:
        reasons = "; ".join(f"{name}: {why}" for name, why in plan.dropped)
        raise LLMConfigError(f"no provider may be used ({reasons})")

    local = settings.llm_local_only
    llm = FallbackLLM(
        plan.chain,
        deadline_s=settings.llm_local_call_deadline_seconds if local
        else settings.llm_call_deadline_seconds,
        call_timeout_s=settings.llm_local_read_timeout_seconds if local
        else settings.llm_read_timeout_seconds,
        max_retry_wait_s=settings.llm_max_wait_seconds,
    )
    return LLMStack(
        llm=llm,
        trust_classes={c.provider: c.trust_class for c in plan.chain},
        model_id=">".join(f"{c.provider}/{c.model}" for c in plan.chain),
        dropped=plan.dropped,
        run_deadline_s=settings.run_local_deadline_seconds if local
        else settings.run_deadline_seconds,
    )