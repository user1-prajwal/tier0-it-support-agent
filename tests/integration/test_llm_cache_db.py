import json
import uuid

import pytest
from sqlalchemy import text

from app.db.llm_cache import PostgresCacheStore, delete_expired
from app.db.runs import create_or_get_run, hash_request
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.llm.cache import CachedLLM
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline, answer_question
from app.retrieval.embedder import HashEmbedder

GOOD = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})
QUESTION = "How do I restart the vpn client?"


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


def cache_rows(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT namespace FROM llm_cache ORDER BY key")).scalars().all()


def test_the_store_serves_fresh_entries_never_expired_ones_and_sweeps_them(engine, clean_db):
    store = PostgresCacheStore(engine)

    store.put("k1", "live", {"text": "one", "model": "m"}, ttl_seconds=60)
    store.put("k1", "live", {"text": "two", "model": "m"}, ttl_seconds=60)  # same key: replaced
    assert store.get("k1") == {"text": "two", "model": "m"}
    assert store.get("missing") is None
    assert cache_rows(engine) == ["live"]

    with engine.begin() as conn:  # move its expiry into the past
        conn.execute(text("UPDATE llm_cache SET expires_at = now() - interval '1 second'"))
    assert store.get("k1") is None  # past its TTL: never served
    assert len(cache_rows(engine)) == 1  # but the row stays until the sweep
    assert delete_expired(engine) == 1
    assert cache_rows(engine) == []


def test_retiring_a_document_empties_the_live_cache_and_leaves_eval_alone(engine, add_document):
    store = PostgresCacheStore(engine)
    store.put("live-key", "live", {"text": "old answer", "model": "m"}, ttl_seconds=3600)
    store.put("eval-key", "eval", {"text": "eval answer", "model": "m"}, ttl_seconds=3600)

    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client.")
    assert sorted(cache_rows(engine)) == ["eval", "live"]  # a new document retires nothing

    add_document("vpn.md", "VPN guide", "internal", "Reinstall the vpn client.")  # a new version
    assert cache_rows(engine) == ["eval"]  # the old version was retired, so live is empty


@pytest.fixture
def demo_users(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")


def ask(pipe, email, question):
    user = get_user_by_email(pipe.engine, email)
    run, _ = create_or_get_run(
        pipe.engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),  # a new key each time: not a replay of a request
        question=question,
        request_hash=hash_request({"question": question}),
    )
    return answer_question(pipe, user, run), run


def llm_step(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(
            text(
                "SELECT cached, provider, trust_class FROM run_steps"
                " WHERE run_id = :id AND step_type = 'llm'"
            ),
            {"id": run_id},
        ).one()


def test_the_same_user_asking_again_skips_the_model_and_another_user_does_not(
    engine, add_document, demo_users
):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    llm = FakeLLM([GOOD, GOOD, GOOD])
    store = PostgresCacheStore(engine)
    pipe = Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=FixedReranker(),
        llm=llm,
        gate_threshold=-2.757,
        trust_classes={"fake": "external"},  # so a cache hit reading "local" means something
        llm_for_answers=lambda scope: CachedLLM(
            llm, store, namespace="live", scope=scope, model_id="fake", ttl_seconds=60
        ),
    )

    first, first_run = ask(pipe, "alice@demo.local", QUESTION)
    again, again_run = ask(pipe, "alice@demo.local", QUESTION)

    assert again == first  # the same reply
    assert len(llm.calls) == 1  # from one model call
    assert tuple(llm_step(engine, first_run.id)) == (False, "fake", "external")
    assert tuple(llm_step(engine, again_run.id)) == (True, "cache", "local")  # nothing left

    ask(pipe, "bob@demo.local", QUESTION)  # identical prompt, different user
    assert len(llm.calls) == 2  # not served from Alice's entry