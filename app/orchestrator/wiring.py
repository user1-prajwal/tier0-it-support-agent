"""Step 9b: turn Settings into a working Pipeline.

build_pipeline is pure wiring: every part is passed in, so tests give it a fake HTTP transport
and the test embedder. The two model loaders are the only slow part (they read the ONNX models
from the cache folder); each runs once per process.
"""

from datetime import timedelta
from functools import lru_cache

from sqlalchemy import Engine

from app.config import Settings
from app.db.llm_cache import PostgresCacheStore
from app.llm.cache import maybe_cached
from app.llm.factory import LLMStack
from app.orchestrator.runner import Pipeline
from app.retrieval.embedder import Embedder, FastEmbedEmbedder
from app.retrieval.rerank import FastEmbedReranker, Reranker


@lru_cache
def _embedder(model_name: str, cache_dir: str) -> Embedder:
    # query_prefix is empty on purpose: the gate threshold was calibrated without it
    # (docs/decisions/0001 and 0005). Changing it means recalibrating the gate.
    return FastEmbedEmbedder(model_name, cache_dir=cache_dir, query_prefix="")


@lru_cache
def _reranker(model_name: str, cache_dir: str) -> Reranker:
    return FastEmbedReranker(model_name, cache_dir=cache_dir)


def load_embedder(settings: Settings) -> Embedder:
    return _embedder(settings.embed_model, settings.embed_cache_dir)


def load_reranker(settings: Settings) -> Reranker:
    return _reranker(settings.rerank_model, settings.embed_cache_dir)


def build_pipeline(
    settings: Settings,
    engine: Engine,
    embedder: Embedder,
    reranker: Reranker,
    stack: LLMStack,
    *,
    cache_namespace: str = "live",
) -> Pipeline:
    store = PostgresCacheStore(engine)

    def llm_for_answers(scope: str):
        # Only the ANSWER call gets a cache, and the scope (one user) is part of every key.
        return maybe_cached(
            stack.llm,
            store,
            mode=settings.llm_cache,
            namespace=cache_namespace,  # the evaluation uses "eval", so live data stays apart
            scope=scope,
            model_id=stack.model_id,
            ttl_seconds=settings.llm_cache_ttl_seconds,
        )

    return Pipeline(
        engine=engine,
        embedder=embedder,
        reranker=reranker,
        llm=stack.llm,
        gate_threshold=settings.gate_threshold,
        trust_classes=stack.trust_classes,
        llm_for_answers=llm_for_answers,
        run_deadline_s=stack.run_deadline_s,
        approval_ttl=timedelta(hours=settings.approval_ttl_hours),
    )