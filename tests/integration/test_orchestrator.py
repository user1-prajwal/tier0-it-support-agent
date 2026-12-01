import json
import uuid

import pytest
from sqlalchemy import text

from app.answer.generate import ABSTAIN_MESSAGE, DEGRADED_BANNER
from app.db.runs import create_or_get_run, hash_request
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.llm.fake import FakeLLM
from app.llm.fallback import AllProvidersFailed
from app.orchestrator.runner import Pipeline, answer_question
from app.retrieval.embedder import HashEmbedder

GOOD = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})
PUBLIC_DOC = ("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
RESTRICTED_DOC = (
    "vpn-admin.md",
    "VPN admin runbook",
    "it_restricted",
    "Rotate the gateway certificate with the admin console.",
)


class FixedReranker:
    """Every candidate gets the same score, so a test chooses whether the gate passes."""

    model_name = "fixed-test-reranker"

    def __init__(self, score):
        self._score = score

    def score(self, query, texts):
        return [self._score] * len(texts)


class BrokenReranker:
    model_name = "broken-test-reranker"

    def score(self, query, texts):
        raise RuntimeError("boom: secret question text")


@pytest.fixture(autouse=True)
def demo_users(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")


def pipeline(engine, llm, *, score=5.0, reranker=None):
    return Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=reranker or FixedReranker(score),
        llm=llm,
        gate_threshold=-2.757,
        trust_classes={"fake": "local"},
    )


def ask(pipe, email, question):
    user = get_user_by_email(pipe.engine, email)
    run, _ = create_or_get_run(
        pipe.engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        question=question,
        request_hash=hash_request({"question": question}),
    )
    return answer_question(pipe, user, run), run


def run_row(engine, run_id):
    with engine.connect() as conn:
        return conn.execute(
            text("SELECT status, outcome, total_tokens, result FROM runs WHERE id = :id"),
            {"id": run_id},
        ).one()


def step_types(engine, run_id):
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT step_type, error, trust_class FROM run_steps"
                " WHERE run_id = :id ORDER BY seq"
            ),
            {"id": run_id},
        ).all()
    return rows


def test_a_readable_answer_is_cited_traced_and_sent_without_any_identity(engine, add_document):
    add_document(*PUBLIC_DOC)
    llm = FakeLLM([GOOD])
    public, run = ask(pipeline(engine, llm), "alice@demo.local", "How do I restart the vpn client?")

    assert public["status"] == "answered" and public["message"] == "Restart the client [1]."
    assert [c["title"] for c in public["citations"]] == ["VPN guide"]
    row = run_row(engine, run.id)
    assert (row.status, row.outcome, row.result) == ("SUCCEEDED", "answered", public)
    assert row.total_tokens > 0
    assert [(s.step_type, s.trust_class) for s in step_types(engine, run.id)] == [
        ("retrieve", None),
        ("gate", None),
        ("llm", "local"),
    ]
    sent = json.dumps(llm.calls[0]["messages"])
    assert "Restart the vpn client" in sent  # the readable chunk went to the model
    assert "alice" not in sent  # the asker's identity did not


def test_a_failed_gate_abstains_without_calling_the_model(engine, add_document):
    add_document(*PUBLIC_DOC)
    llm = FakeLLM([])  # any call at all raises: the gate must stop the flow first
    public, run = ask(
        pipeline(engine, llm, score=-9.0), "alice@demo.local", "How do I restart the vpn client?"
    )

    assert public == {
        "status": "abstained",
        "message": ABSTAIN_MESSAGE,
        "citations": [],
        "ticket_offer": True,
    }
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("ABSTAINED", "no_relevant_context")
    assert [s.step_type for s in step_types(engine, run.id)] == ["retrieve", "gate"]


def test_a_restricted_document_is_invisible_to_the_flow_and_the_reply_gives_nothing_away(
    engine, add_document
):
    add_document(*RESTRICTED_DOC)
    question = "How do I rotate the gateway certificate?"

    llm = FakeLLM([])  # alice may not read the only document, so the model is never called
    about_it, _ = ask(pipeline(engine, llm), "alice@demo.local", question)
    about_nothing, _ = ask(pipeline(engine, llm), "alice@demo.local", "Who won the cricket final?")
    assert about_it == about_nothing  # same reply whether the document exists or not
    assert about_it["message"] == ABSTAIN_MESSAGE and llm.calls == []

    llm = FakeLLM([GOOD])  # bob (helpdesk) may read it, so the same question is answered
    answered, _ = ask(pipeline(engine, llm), "bob@demo.local", question)
    assert answered["status"] == "answered"
    assert "Rotate the gateway certificate" in json.dumps(llm.calls[0]["messages"])


def test_all_providers_down_still_returns_the_readable_sources(engine, add_document):
    add_document(*PUBLIC_DOC)
    llm = FakeLLM([AllProvidersFailed(["groq/m: unavailable"])])
    public, run = ask(pipeline(engine, llm), "alice@demo.local", "How do I restart the vpn client?")

    assert public["status"] == "degraded" and public["message"] == DEGRADED_BANNER
    assert [c["title"] for c in public["citations"]] == ["VPN guide"]
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("SUCCEEDED", "provider_unavailable")
    assert "answer_check" in [s.step_type for s in step_types(engine, run.id)]


def test_an_unexpected_failure_is_recorded_and_never_leaves_a_run_stuck(engine, add_document):
    add_document(*PUBLIC_DOC)
    pipe = pipeline(engine, FakeLLM([]), reranker=BrokenReranker())
    user = get_user_by_email(engine, "alice@demo.local")
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        question="How do I restart the vpn client?",
        request_hash="x",
    )
    with pytest.raises(RuntimeError):
        answer_question(pipe, user, run)

    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("FAILED", "internal_error")
    last = step_types(engine, run.id)[-1]
    assert (last.step_type, last.error) == ("error", "RuntimeError")  # the type, never the message
    assert "secret question text" not in json.dumps(row.result)