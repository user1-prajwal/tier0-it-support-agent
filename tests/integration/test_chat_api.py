import json

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.db.runs import create_or_get_run, hash_request
from app.db.users import get_user_by_email
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
GOOD = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})
QUESTION = "How do I restart the vpn client?"
KEY = "key-0001-abcdef"


class FixedReranker:
    """Every candidate gets the same score, so the gate passes."""

    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def chat(auth_client, engine, add_document):
    """The real app with a scripted model. Returns (client, llm)."""
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    llm = FakeLLM([GOOD, GOOD, GOOD, GOOD])
    pipe = Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=FixedReranker(),
        llm=llm,
        gate_threshold=-2.757,
        trust_classes={"fake": "local"},
    )
    overrides = auth_client.app.dependency_overrides
    overrides[get_pipeline] = lambda: pipe
    overrides[get_request_limiter] = lambda: RequestLimiter(max_requests=100, window_seconds=60)
    return auth_client, llm


def headers_for(client, email, key=KEY):
    login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    return headers


def post(client, headers, question=QUESTION):
    return client.post("/chat", json={"question": question}, headers=headers)


def count_runs(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM runs")).scalar()


def test_bad_requests_are_refused_before_any_run_exists(chat, engine):
    client, llm = chat

    assert client.post("/chat", json={"question": QUESTION}).status_code == 401  # no token

    alice = headers_for(client, "alice@demo.local", key=None)
    assert post(client, alice).status_code == 400  # no Idempotency-Key
    for bad_key in ("short", "has spaces in it", "x" * 129, "semi;colon-key"):
        assert post(client, {**alice, "Idempotency-Key": bad_key}).status_code == 400

    keyed = {**alice, "Idempotency-Key": KEY}
    assert post(client, keyed, "   ").status_code == 422  # blank question
    assert post(client, keyed, "x" * 1001).status_code == 422  # over the length limit

    assert count_runs(engine) == 0
    assert llm.calls == []


def test_a_replay_returns_the_stored_reply_without_running_the_flow_again(chat, engine):
    client, llm = chat
    alice = headers_for(client, "alice@demo.local")

    first = post(client, alice)
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "SUCCEEDED"
    assert body["reply"]["message"] == "Restart the client [1]."
    assert [c["title"] for c in body["reply"]["citations"]] == ["VPN guide"]
    assert "outcome" not in body and "outcome" not in body["reply"]  # never shown to the client

    replay = post(client, alice)
    assert replay.status_code == 200
    assert replay.json() == body  # byte-for-byte the same answer
    assert len(llm.calls) == 1  # the model was not called again
    assert count_runs(engine) == 1


def test_a_reused_key_with_a_different_question_is_refused_and_keys_are_per_user(chat, engine):
    client, llm = chat
    alice = headers_for(client, "alice@demo.local")
    first = post(client, alice)

    changed = post(client, alice, "A completely different question?")
    assert changed.status_code == 422
    assert "different request" in changed.json()["detail"]

    # Bob sends the very same key: it is his own run, not a replay of Alice's.
    bob = headers_for(client, "bob@demo.local")
    bobs = post(client, bob, "How do I restart the vpn client today?")
    assert bobs.status_code == 200
    assert bobs.json()["run_id"] != first.json()["run_id"]
    assert count_runs(engine) == 2


def test_a_replay_of_a_run_still_in_progress_reports_it_and_does_not_start_another(chat, engine):
    client, llm = chat
    alice = headers_for(client, "alice@demo.local")
    user = get_user_by_email(engine, "alice@demo.local")
    create_or_get_run(  # a run that was started and never finished
        engine,
        user_id=user.id,
        idempotency_key=KEY,
        question=QUESTION,
        request_hash=hash_request({"question": QUESTION}),
    )

    replay = post(client, alice)
    assert replay.status_code == 200
    assert replay.json()["status"] == "RUNNING"
    assert replay.json()["reply"] is None
    assert llm.calls == []
    assert count_runs(engine) == 1


def test_the_per_user_rate_limit_answers_429_before_creating_a_run(chat, engine):
    client, llm = chat
    limiter = RequestLimiter(max_requests=2, window_seconds=60)
    client.app.dependency_overrides[get_request_limiter] = lambda: limiter
    alice_keys = [f"alice-key-{i:04d}" for i in range(3)]
    alice = headers_for(client, "alice@demo.local")

    assert post(client, {**alice, "Idempotency-Key": alice_keys[0]}).status_code == 200
    assert post(client, {**alice, "Idempotency-Key": alice_keys[1]}).status_code == 200
    blocked = post(client, {**alice, "Idempotency-Key": alice_keys[2]})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert count_runs(engine) == 2
    assert len(llm.calls) == 2

    bob = headers_for(client, "bob@demo.local", key="bob-key-0001")
    assert post(client, bob).status_code == 200  # Bob has his own allowance