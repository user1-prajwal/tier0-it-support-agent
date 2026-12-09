"""get_pipeline: build once, and refuse with 503 BEFORE loading any model when not configured."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import chat
from app.config import Settings
from app.retrieval.embedder import HashEmbedder


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


def settings(**overrides):
    return Settings(_env_file=None, database_url="postgresql+psycopg://unused", **overrides)


def a_request():
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))


@pytest.fixture
def loads(monkeypatch):
    """Replace the two slow model loaders with counters, so no model is ever downloaded."""
    calls = {"embedder": 0, "reranker": 0}

    def load_embedder(s):
        calls["embedder"] += 1
        return HashEmbedder()

    def load_reranker(s):
        calls["reranker"] += 1
        return FixedReranker()

    monkeypatch.setattr(chat, "load_embedder", load_embedder)
    monkeypatch.setattr(chat, "load_reranker", load_reranker)
    return calls


@pytest.mark.parametrize(
    "options",
    [
        {"llm_provider": "fake"},  # no real model configured
        {"llm_provider": "groq", "groq_api_key": None},  # the key is missing
    ],
)
def test_an_unusable_configuration_answers_503_and_loads_no_model(loads, options, caplog):
    with pytest.raises(HTTPException) as caught:
        chat.get_pipeline(a_request(), settings(**options), engine=object())

    assert caught.value.status_code == 503
    assert caught.value.detail == "The answer service is not configured."
    assert loads == {"embedder": 0, "reranker": 0}  # the config check came first


def test_a_model_that_cannot_load_answers_503_and_is_retried_on_the_next_request(
    loads, monkeypatch
):
    request = a_request()
    s = settings(llm_provider="groq", groq_api_key="gsk-test-key-not-a-real-key")
    monkeypatch.setattr(chat, "load_embedder", lambda s: (_ for _ in ()).throw(OSError("offline")))

    with pytest.raises(HTTPException) as caught:
        chat.get_pipeline(request, s, engine=object())
    assert caught.value.status_code == 503
    # Not the "not configured" text: the key is fine, so telling the person to fix it would mislead.
    assert caught.value.detail == chat.MODELS_UNAVAILABLE != chat.NOT_CONFIGURED
    assert not hasattr(request.app.state, "pipeline")  # a failure is never remembered

    monkeypatch.setattr(chat, "load_embedder", lambda s: HashEmbedder())
    assert chat.get_pipeline(request, s, engine=object()) is not None  # the retry works


def test_the_pipeline_is_built_once_and_reused(loads):
    request = a_request()
    s = settings(llm_provider="groq", groq_api_key="gsk-test-key-not-a-real-key")

    first = chat.get_pipeline(request, s, engine=object())
    second = chat.get_pipeline(request, s, engine=object())

    assert first is second
    assert loads == {"embedder": 1, "reranker": 1}