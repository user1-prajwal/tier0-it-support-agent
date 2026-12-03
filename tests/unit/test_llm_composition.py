"""The production stack is wrapper(wrapper(FallbackLLM(chain))). A chain of providers has no single
provider, model or trust class, so the wrappers must work on anything that has a chat() method.
(Found by the first real wiring test: the wrappers used to copy those three attributes.)
"""

from app.llm.cache import CachedLLM
from app.llm.deadline import DeadlineLLM
from app.llm.fake import FakeLLM
from app.llm.fallback import FallbackLLM

MESSAGES = [{"role": "user", "content": "hi"}]


class DictStore:
    def __init__(self):
        self.rows = {}

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, namespace, response, ttl_seconds):
        self.rows[key] = response


def chain(*replies):
    inner = FakeLLM(list(replies))
    return FallbackLLM([inner]), inner


def test_a_deadline_wrapper_can_wrap_a_provider_chain():
    llm, inner = chain("ok")

    assert DeadlineLLM(llm, lambda: 30.0).chat(MESSAGES).text == "ok"
    assert inner.calls[0]["timeout"] <= 30.0


def test_a_cache_can_wrap_a_provider_chain_and_serves_the_second_call_itself():
    llm, inner = chain("answer")
    cached = CachedLLM(
        llm, DictStore(), namespace="live", scope="user:1", model_id="chain", ttl_seconds=60
    )

    first = cached.chat(MESSAGES)
    second = cached.chat(MESSAGES)

    assert (first.text, first.cached) == ("answer", False)
    assert (second.text, second.cached, second.provider) == ("answer", True, "cache")
    assert len(inner.calls) == 1


def test_the_full_production_stack_composes():
    llm, inner = chain("answer")
    cached = CachedLLM(
        llm, DictStore(), namespace="live", scope="user:1", model_id="chain", ttl_seconds=60
    )

    assert DeadlineLLM(cached, lambda: 30.0).chat(MESSAGES).text == "answer"