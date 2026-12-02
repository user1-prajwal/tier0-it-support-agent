import json
import uuid

import pytest
from sqlalchemy import text

from app.answer.generate import DEGRADED_BANNER
from app.db.runs import create_or_get_run, hash_request
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline, answer_question
from app.retrieval.embedder import HashEmbedder

GOOD = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})
BAD = json.dumps({"can_answer": True, "answer": "Restart it [9].", "citations": [9]})  # no source 9
QUESTION = "How do I restart the vpn client?"


class Clock:
    """Time moves only when a test says so, so no test waits for real."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class SlowReranker:
    """Scores every candidate the same and 'takes' a number of seconds to do it."""

    model_name = "slow-test-reranker"

    def __init__(self, clock, seconds):
        self._clock, self._seconds = clock, seconds

    def score(self, query, texts):
        self._clock.now += self._seconds
        return [5.0] * len(texts)


@pytest.fixture
def demo_users(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")


def run_question(engine, clock, llm, *, rerank_seconds=0.0):
    pipe = Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=SlowReranker(clock, rerank_seconds),
        llm=llm,
        gate_threshold=-2.757,
        trust_classes={"fake": "local"},
        run_deadline_s=60,
        clock=clock,
    )
    user = get_user_by_email(engine, "alice@demo.local")
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        question=QUESTION,
        request_hash=hash_request({"question": QUESTION}),
    )
    return answer_question(pipe, user, run), run


def run_outcome(engine, run_id):
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, outcome FROM runs WHERE id = :id"), {"id": run_id}
        ).one()
        errors = conn.execute(
            text("SELECT error FROM run_steps WHERE run_id = :id AND error IS NOT NULL"),
            {"id": run_id},
        ).scalars().all()
    return tuple(row), errors


def test_a_run_that_used_up_its_time_before_the_answer_step_returns_the_sources_only(
    engine, add_document, demo_users
):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    llm = FakeLLM([])  # any call at all raises: the model must not be contacted
    clock = Clock()

    public, run = run_question(engine, clock, llm, rerank_seconds=100)  # retrieval ate 100s of 60s

    assert public["status"] == "degraded" and public["message"] == DEGRADED_BANNER
    assert [c["title"] for c in public["citations"]] == ["VPN guide"]
    assert llm.calls == []
    outcome, errors = run_outcome(engine, run.id)
    assert outcome == ("SUCCEEDED", "provider_unavailable")
    assert any("run deadline" in error for error in errors)  # the trace says why


def test_a_regeneration_that_no_longer_fits_in_the_run_is_not_attempted(
    engine, add_document, demo_users
):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    clock = Clock()

    def first_call_takes_the_rest_of_the_time(messages):
        clock.now += 59  # leaves 1s, under the 2s minimum for another call
        return BAD  # and the reply is invalid, so the answer layer wants to regenerate

    llm = FakeLLM([first_call_takes_the_rest_of_the_time, GOOD])

    public, run = run_question(engine, clock, llm)

    assert public["status"] == "degraded"
    assert len(llm.calls) == 1  # the regeneration was refused, not sent
    assert run_outcome(engine, run.id)[0] == ("SUCCEEDED", "provider_unavailable")