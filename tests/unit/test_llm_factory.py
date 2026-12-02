import json

import httpx
import pytest

from app.config import Settings
from app.llm.factory import LLMConfigError, build_llm
from app.llm.privacy import question_message

KEY = "gsk-test-key-not-a-real-key"
GEMINI_KEY = "AIza-test-key-not-a-real-key"


def settings(**overrides):
    return Settings(_env_file=None, database_url="postgresql+psycopg://unused", **overrides)


def recording_client(seen):
    def handler(request):
        seen.append(request)
        reply = {"choices": [{"message": {"content": "{}"}}], "usage": {}}
        return httpx.Response(200, json=reply)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_the_groq_request_is_built_from_settings_and_redacted_without_any_network_call():
    seen = []
    stack = build_llm(
        settings(llm_provider="groq", groq_api_key=KEY), http_client=recording_client(seen)
    )

    question = question_message("why does this fail? token=" + "abcd1234" * 4)
    stack.llm.chat([question], json_mode=True, max_tokens=123)

    request = seen[0]
    sent = json.loads(request.content)
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert sent["model"] == "openai/gpt-oss-20b"
    assert sent["max_completion_tokens"] == 123 and "max_tokens" not in sent
    assert sent["response_format"] == {"type": "json_object"}
    assert (sent["reasoning_effort"], sent["include_reasoning"]) == ("low", False)
    assert "abcd1234" not in request.content.decode()  # the secret never left
    assert "user_authored" not in request.content.decode()  # nor did our internal flag
    assert stack.trust_classes == {"groq": "external"}
    assert stack.model_id == "groq/openai/gpt-oss-20b"


def test_the_chain_follows_the_settings_and_local_only_leaves_just_the_local_provider():
    options = {
        "llm_provider": "groq",
        "groq_api_key": KEY,
        "llm_fallbacks": "ollama",
        "ollama_model": "llama3.2",
    }

    stack = build_llm(settings(**options))
    assert [(p, c) for p, c in stack.trust_classes.items()] == [
        ("groq", "external"),
        ("ollama", "local"),
    ]
    assert stack.model_id == "groq/openai/gpt-oss-20b>ollama/llama3.2"
    assert stack.run_deadline_s == 60

    local = build_llm(settings(**options, llm_local_only=True))
    assert local.trust_classes == {"ollama": "local"}
    assert [name for name, _ in local.dropped] == ["groq"]
    assert local.run_deadline_s == 180  # a laptop CPU gets the longer budget


def test_the_gemini_request_is_built_from_settings_and_redacted():
    seen = []
    stack = build_llm(
        settings(
            llm_provider="gemini",
            allow_training_providers=True,
            gemini_api_key=GEMINI_KEY,
            gemini_model="some-gemini-model",
            gemini_reasoning_effort="low",
        ),
        http_client=recording_client(seen),
    )

    question = question_message("why does this fail? token=" + "abcd1234" * 4)
    stack.llm.chat([question], json_mode=True)

    request = seen[0]
    sent = json.loads(request.content)
    assert str(request.url) == (
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    )
    assert request.headers["authorization"] == f"Bearer {GEMINI_KEY}"
    assert sent["model"] == "some-gemini-model" and sent["reasoning_effort"] == "low"
    assert "abcd1234" not in request.content.decode()  # redacted: Google may read this
    assert stack.trust_classes == {"gemini": "external_may_train"}
    assert stack.model_id == "gemini/some-gemini-model"


def test_gemini_is_left_out_of_the_chain_unless_training_providers_are_allowed():
    options = {
        "llm_provider": "groq",
        "groq_api_key": KEY,
        "llm_fallbacks": "gemini",
        "gemini_api_key": GEMINI_KEY,
        "gemini_model": "some-gemini-model",
    }

    default = build_llm(settings(**options))
    assert list(default.trust_classes) == ["groq"]  # a Groq outage then ends in degraded mode
    assert [name for name, _ in default.dropped] == ["gemini"]

    allowed = build_llm(settings(**options, allow_training_providers=True))
    assert allowed.trust_classes == {"groq": "external", "gemini": "external_may_train"}
    assert allowed.model_id == "groq/openai/gpt-oss-20b>gemini/some-gemini-model"


@pytest.mark.parametrize(
    "overrides",
    [
        {"llm_provider": "fake"},  # nothing configured
        {"llm_provider": "groq"},  # no key
        {"llm_provider": "groq", "groq_api_key": KEY, "llm_local_only": True},  # nothing local
        {"llm_provider": "ollama"},  # no model name
        {"llm_provider": "openrouter"},  # not built in this project yet
        {"llm_provider": "gemini", "allow_training_providers": True, "gemini_model": "m"},
        {"llm_provider": "gemini", "allow_training_providers": True, "gemini_api_key": GEMINI_KEY},
        {"llm_provider": "gemini", "gemini_api_key": GEMINI_KEY, "gemini_model": "m"},
    ],
    ids=[
        "fake",
        "groq-no-key",
        "local-only-without-local",
        "ollama-no-model",
        "openrouter",
        "gemini-no-key",
        "gemini-no-model",
        "gemini-not-allowed",
    ],
)
def test_an_unusable_configuration_is_refused_with_a_clear_message(overrides):
    with pytest.raises(LLMConfigError) as refused:
        build_llm(settings(**overrides))
    assert KEY not in str(refused.value) and GEMINI_KEY not in str(refused.value)