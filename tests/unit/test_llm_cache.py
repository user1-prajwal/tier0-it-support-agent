import json

import pytest

from app.llm.cache import CachedLLM, maybe_cached
from app.llm.client import LLMResult, ProviderDown
from app.llm.fake import FakeLLM

GOOD = json.dumps({"can_answer": True, "answer": "Restart it [1].", "citations": [1]})
MESSAGES = [
    {"role": "system", "content": "Answer from the context."},
    {"role": "user", "content": "How do I restart the vpn client?", "user_authored": True},
]


class MemoryStore:
    """Stands in for the database. Records what was written so tests can assert on it."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.puts: list[tuple[str, str, int]] = []  # (key, namespace, ttl_seconds)

    def get(self, key):
        return self.rows.get(key)

    def put(self, key, namespace, response, ttl_seconds):
        self.rows[key] = response
        self.puts.append((key, namespace, ttl_seconds))


def cached(inner, store, *, scope="user:1", model_id="fake-model", namespace="live"):
    return CachedLLM(
        inner, store, namespace=namespace, scope=scope, model_id=model_id, ttl_seconds=60
    )


def test_an_identical_call_from_the_same_scope_is_served_from_the_cache_and_other_scopes_miss():
    inner, store = FakeLLM([GOOD, GOOD]), MemoryStore()

    first = cached(inner, store).chat(MESSAGES, json_mode=True)
    again = cached(inner, store).chat(MESSAGES, json_mode=True)  # a new object, as per request

    assert len(inner.calls) == 1  # the model was asked once
    assert again.cached is True and first.cached is False
    assert again.text == first.text
    assert (again.provider, again.tokens_in, again.tokens_out) == ("cache", 0, 0)  # no quota used

    cached(inner, store, scope="user:2").chat(MESSAGES, json_mode=True)  # another user
    assert len(inner.calls) == 2  # never served across users
    assert [namespace for _, namespace, _ in store.puts] == ["live", "live"]


@pytest.mark.parametrize(
    "change",
    [
        {"scope": "user:2"},
        {"model_id": "another-model"},
        {"namespace": "eval"},
        {"max_tokens": 300},
        {"json_mode": False},
        {"messages": [*MESSAGES[:1], {"role": "user", "content": "A different question?"}]},
    ],
    ids=["scope", "model", "namespace", "max_tokens", "json_mode", "messages"],
)
def test_anything_that_changes_the_call_changes_the_cache_key(change):
    inner, store = FakeLLM([GOOD, GOOD]), MemoryStore()
    setup = {k: change[k] for k in ("scope", "model_id", "namespace") if k in change}
    call = {"messages": MESSAGES, "json_mode": True, "max_tokens": 600}
    call |= {k: change[k] for k in ("messages", "json_mode", "max_tokens") if k in change}

    cached(inner, store).chat(MESSAGES, json_mode=True)
    cached(inner, store, **setup).chat(**call)

    assert len(inner.calls) == 2  # the second call was a miss
    assert len(store.rows) == 2


@pytest.mark.parametrize(
    ("script", "kwargs"),
    [
        ([GOOD, GOOD], {"temperature": 0.7}),  # only temperature 0 is cached
        (["", GOOD], {"json_mode": True}),  # an empty reply is not worth keeping
        (["not json at all", GOOD], {"json_mode": True}),  # json_mode asked, json not returned
        ([ProviderDown("down"), GOOD], {"json_mode": True}),  # a failure is never cached
    ],
    ids=["temperature", "empty", "not-json", "failure"],
)
def test_calls_that_must_not_be_cached_are_not_stored(script, kwargs):
    inner, store = FakeLLM(script), MemoryStore()
    llm = cached(inner, store)

    try:
        llm.chat(MESSAGES, **kwargs)
    except ProviderDown:
        pass
    assert store.puts == []

    llm.chat(MESSAGES, **kwargs)  # so the same call goes to the model again
    assert len(inner.calls) == 2


def test_a_broken_cache_never_breaks_an_answer():
    class BrokenStore:
        def get(self, key):
            raise RuntimeError("database down: secret question text")

        def put(self, key, namespace, response, ttl_seconds):
            raise RuntimeError("database down")

    inner = FakeLLM([GOOD, GOOD])
    llm = cached(inner, BrokenStore())

    assert llm.chat(MESSAGES, json_mode=True).text == GOOD
    assert llm.chat(MESSAGES, json_mode=True).text == GOOD
    assert len(inner.calls) == 2  # the model answered both, the cache failed open


def test_the_cache_setting_decides_whether_a_client_is_wrapped():
    inner, store = FakeLLM([]), MemoryStore()

    def wrap(mode, namespace):
        return maybe_cached(
            inner,
            store,
            mode=mode,
            namespace=namespace,
            scope="user:1",
            model_id="m",
            ttl_seconds=60,
        )

    assert wrap("off", "live") is inner
    assert wrap("eval_only", "live") is inner
    assert isinstance(wrap("eval_only", "eval"), CachedLLM)
    assert isinstance(wrap("answers", "live"), CachedLLM)


def test_a_cache_hit_reports_the_model_that_first_answered():
    inner, store = FakeLLM([GOOD]), MemoryStore()
    cached(inner, store).chat(MESSAGES, json_mode=True)

    hit = cached(inner, store).chat(MESSAGES, json_mode=True)

    assert isinstance(hit, LLMResult) and hit.model == "fake"
    stored = next(iter(store.rows.values()))
    assert set(stored) == {"text", "model"}  # the prompt itself is never stored