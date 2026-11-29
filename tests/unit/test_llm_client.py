
import json

import httpx
import pytest

from app.llm.client import BadRequest, ProviderDown, RateLimited
from app.llm.fake import FakeLLM
from app.llm.openai_compat import OpenAICompatClient

KEY = "sk-test-key-0123456789abcdef"
MESSAGES = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]


def make_client(handler, **options):
    return OpenAICompatClient(
        "https://llm.example/v1/",
        KEY,
        "test-model",
        provider="testprov",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        **options,
    )


def ok_body(content="Hello", prompt=11, completion=3):
    usage = {"prompt_tokens": prompt, "completion_tokens": completion}
    return {"choices": [{"message": {"content": content}}], "usage": usage}


def failing(status, headers=None):
    return lambda request: httpx.Response(
        status, headers=headers or {}, json={"error": {"message": "nope"}}
    )


def test_a_successful_call_sends_the_expected_request_and_reads_the_reply():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=ok_body())

    result = make_client(handler).chat(MESSAGES, json_mode=True, max_tokens=50)

    assert seen["url"] == "https://llm.example/v1/chat/completions"
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["body"] == {
        "model": "test-model",
        "messages": MESSAGES,
        "max_tokens": 50,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
    }
    assert (result.text, result.tokens_in, result.tokens_out) == ("Hello", 11, 3)
    assert (result.provider, result.model, result.cached) == ("testprov", "test-model", False)

    flagged = [{"role": "user", "content": "Hi", "user_authored": True}]
    make_client(handler).chat(flagged)
    assert seen["body"]["messages"] == [{"role": "user", "content": "Hi"}]  # the flag is ours only

    # Without JSON mode there is no response_format. Provider quirks are plain settings.
    quirky = make_client(
        handler, max_tokens_field="max_completion_tokens", extra_params={"reasoning_effort": "low"}
    )
    quirky.chat(MESSAGES, max_tokens=70)
    assert "response_format" not in seen["body"]
    assert seen["body"]["max_completion_tokens"] == 70 and "max_tokens" not in seen["body"]
    assert seen["body"]["reasoning_effort"] == "low"


def test_http_failures_map_to_typed_errors():
    with pytest.raises(RateLimited) as limited:
        make_client(failing(429, {"retry-after": "7"})).chat(MESSAGES)
    assert limited.value.retry_after == 7.0

    with pytest.raises(RateLimited) as unspecified:
        make_client(failing(429)).chat(MESSAGES)
    assert unspecified.value.retry_after is None

    for status in (500, 503):
        with pytest.raises(ProviderDown):
            make_client(failing(status)).chat(MESSAGES)
    for status in (400, 401):
        with pytest.raises(BadRequest):
            make_client(failing(status)).chat(MESSAGES)


def test_network_failures_and_malformed_replies_count_as_the_provider_being_down():
    def times_out(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refuses(request):
        raise httpx.ConnectError("refused", request=request)

    handlers = [
        times_out,
        refuses,
        lambda request: httpx.Response(200, text="<html>not json</html>"),
        lambda request: httpx.Response(200, json={"choices": []}),
    ]
    for handler in handlers:
        with pytest.raises(ProviderDown):
            make_client(handler).chat(MESSAGES)


def test_the_api_key_never_appears_in_errors_or_repr():
    client = make_client(failing(401))
    with pytest.raises(BadRequest) as info:
        client.chat(MESSAGES)
    assert KEY not in str(info.value)
    assert KEY not in repr(client)


def test_fake_llm_follows_its_script_and_fails_loudly_on_an_unexpected_call():
    fake = FakeLLM(["first", ProviderDown("down"),lambda messages: messages[-1]["content"].upper()])

    assert fake.chat(MESSAGES).text == "first"
    with pytest.raises(ProviderDown):
        fake.chat(MESSAGES)
    assert fake.chat(MESSAGES).text == "HI"
    assert len(fake.calls) == 3 and fake.calls[0]["messages"] == MESSAGES

    with pytest.raises(AssertionError):  # a call nobody scripted is a bug in the test or the code
        fake.chat(MESSAGES)
