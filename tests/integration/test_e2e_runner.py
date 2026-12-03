"""run_one: one evaluation question through the real pipeline, with HTTP faked at the transport.

A typo in the runner's SQL must fail HERE, not after spending provider quota on a real run.
"""

import json

import httpx
import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.seed import seed_demo_users
from app.llm.factory import build_llm
from app.orchestrator.wiring import build_pipeline
from app.retrieval.embedder import HashEmbedder
from eval.dataset import Question
from eval.e2e import verdict
from eval.run_e2e import readable_sections, run_one

EMAIL = "alice@demo.local"
QUESTION = "How do I restart the vpn client?"
ANSWER = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})


class ScriptedReranker:
    model_name = "scripted-test-reranker"

    def __init__(self, score):
        self._score = score

    def score(self, query, texts):
        return [self._score] * len(texts)


class FakeGroq:
    def __init__(self):
        self.requests = []
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request):
        self.requests.append(request)
        body = {
            "choices": [{"message": {"content": ANSWER}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 15},
        }
        return httpx.Response(200, json=body)


@pytest.fixture
def vpn_gold(engine, add_document):
    seed_demo_users(engine, "password-for-tests")
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT d.source_uri, c.heading_path FROM chunks c "
                "JOIN documents d ON d.id = c.document_id"
            )
        ).one()
    return ((row.source_uri, row.heading_path),)


def pipeline(engine, groq, reranker_score):
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://unused",
        llm_provider="groq",
        groq_api_key="gsk-test-key-not-a-real-key",
    )
    stack = build_llm(settings, http_client=groq.client)
    return build_pipeline(
        settings,
        engine,
        HashEmbedder(),
        ScriptedReranker(reranker_score),
        stack,
        cache_namespace="eval",
    )


def question(gold, *, answerable=True, qid="q900"):
    category = "single_document" if answerable else "unanswerable"
    return Question(qid, category, EMAIL, QUESTION, answerable, gold if answerable else ())


def test_an_answered_question_is_scored_with_its_citations_tokens_and_permission_check(
    engine, vpn_gold
):
    groq = FakeGroq()
    pipe = pipeline(engine, groq, reranker_score=5.0)
    q = question(vpn_gold)

    o = run_one(engine, pipe, q, readable_sections(engine, EMAIL))

    assert verdict(o) == "answered" and o.outcome == "answered"
    assert o.cited == vpn_gold  # the citation resolved back to (source_uri, heading_path)
    assert (o.llm_calls, o.cached_calls, o.tokens_in, o.tokens_out) == (1, 0, 120, 15)
    assert o.unreadable_citations == 0


def test_the_same_question_again_comes_from_the_eval_cache_and_costs_no_request(
    engine, vpn_gold
):
    groq = FakeGroq()
    pipe = pipeline(engine, groq, reranker_score=5.0)
    readable = readable_sections(engine, EMAIL)

    run_one(engine, pipe, question(vpn_gold), readable)
    again = run_one(engine, pipe, question(vpn_gold), readable)

    assert (again.llm_calls, again.cached_calls, again.tokens_in) == (0, 1, 0)
    assert len(groq.requests) == 1  # this is what makes an interrupted run cheap to repeat


def test_a_gate_abstention_is_scored_with_no_provider_call(engine, vpn_gold):
    groq = FakeGroq()
    pipe = pipeline(engine, groq, reranker_score=-10.0)  # below the gate threshold

    o = run_one(engine, pipe, question(vpn_gold, answerable=False), set())

    assert o.outcome == "no_relevant_context" and verdict(o) == "correct_abstain"
    assert (o.llm_calls, o.cited) == (0, ())
    assert groq.requests == []


def test_a_citation_to_a_section_the_asker_may_not_read_is_counted(engine, vpn_gold):
    groq = FakeGroq()
    pipe = pipeline(engine, groq, reranker_score=5.0)

    o = run_one(engine, pipe, question(vpn_gold), readable=set())  # pretend nothing is readable

    assert o.unreadable_citations == 1