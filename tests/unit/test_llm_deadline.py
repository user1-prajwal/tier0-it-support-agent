import pytest

from app.llm.deadline import DeadlineLLM
from app.llm.fake import FakeLLM
from app.llm.fallback import AllProvidersFailed

MESSAGES = [{"role": "user", "content": "hi"}]


def test_a_call_is_bounded_by_the_time_left_in_the_run():
    inner = FakeLLM(["a", "b", "c"])

    DeadlineLLM(inner, lambda: 30.0).chat(MESSAGES)  # no timeout asked for: use what is left
    DeadlineLLM(inner, lambda: 30.0).chat(MESSAGES, timeout=10.0)  # a shorter ask is kept
    DeadlineLLM(inner, lambda: 5.0).chat(MESSAGES, timeout=10.0)  # a longer ask is cut down

    assert [call["timeout"] for call in inner.calls] == [30.0, 10.0, 5.0]


def test_a_call_does_not_start_when_less_than_two_seconds_remain():
    inner = FakeLLM(["ok"])

    with pytest.raises(AllProvidersFailed) as refused:
        DeadlineLLM(inner, lambda: 1.99).chat(MESSAGES)
    assert "run deadline" in str(refused.value)
    assert inner.calls == []  # the provider was never contacted

    assert DeadlineLLM(inner, lambda: 2.0).chat(MESSAGES).text == "ok"  # exactly 2s is enough


def test_the_wrapper_looks_like_the_client_it_wraps():
    inner = FakeLLM([])
    wrapped = DeadlineLLM(inner, lambda: 10.0)
    assert (wrapped.provider, wrapped.model, wrapped.trust_class) == ("fake", "fake", "local")