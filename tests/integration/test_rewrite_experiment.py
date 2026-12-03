"""evaluate(): one question through the rewrite experiment, with HTTP faked at the transport.

The point of these tests is the wiring: the REWRITTEN query is what retrieval and the reranker
see, and the ORIGINAL question is what the model is asked to answer.
"""

import json

import httpx
import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.llm.factory import build_llm
from app.retrieval.embedder import HashEmbedder
from eval.dataset import Question
from eval.run_rewrite import evaluate

EMAIL = "alice@demo.local"
ORIGINAL = "My notebook loses the wireless signal in one room, what should I report?"
REWRITTEN = "wifi weak signal troubleshooting details to report"
ANSWER = json.dumps({"can_answer": True, "answer": "Report the room [1].", "citations": [1]})


class QueryKeyedReranker:
    """Scores the ORIGINAL question low and anything else high: the gate then shows which it got."""

    model_name = "query-keyed-test-reranker"

    def __init__(self, original_score, other_score):
        self._original, self._other = original_score, other_score

    def score(self, query, texts):
        return [self._original if query == ORIGINAL else self._other] * len(texts)


class FakeGroq:
    def __init__(self):
        self.requests = []
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request):
        self.requests.append(request)
        answering = "CONTEXT" in request.content.decode()
        content = ANSWER if answering else REWRITTEN
        body = {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
        }
        return httpx.Response(200, json=body)


@pytest.fixture
def setup(engine, add_document):
    seed_demo_users(engine, "password-for-tests")
    add_document("wifi.md", "Wi-Fi guide", "internal", "Report the room and the weak signal.")
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT d.source_uri, c.heading_path FROM chunks c "
                "JOIN documents d ON d.id = c.document_id"
            )
        ).one()
    gold = ((row.source_uri, row.heading_path),)
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://unused",
        llm_provider="groq",
        groq_api_key="gsk-test-key-not-a-real-key",
    )
    groq = FakeGroq()
    llm = build_llm(settings, http_client=groq.client).llm
    question = Question("q900", "paraphrase", EMAIL, ORIGINAL, True, gold)
    return groq, llm, question, get_user_by_email(engine, EMAIL)


def run(engine, setup, reranker):
    groq, llm, question, user = setup
    row = evaluate(engine, llm, HashEmbedder(), reranker, user, question, "false_abstain", -2.757)
    return groq, row


def test_a_rewrite_that_lifts_the_gate_score_rescues_the_question(engine, setup):
    groq, row = run(engine, setup, QueryKeyedReranker(original_score=-10.0, other_score=5.0))

    assert (row["best_before"], row["best_after"]) == (-10.0, 5.0)
    assert row["rewrote"] and row["query"] == REWRITTEN
    assert row["gate_passed"] and row["outcome"] == "answered" and row["gold_hit"]
    rewrite_request, answer_request = (r.content.decode() for r in groq.requests)
    assert ORIGINAL in rewrite_request  # the rewrite sees the question
    assert ORIGINAL in answer_request  # the model answers the ORIGINAL question ...
    assert REWRITTEN not in answer_request  # ... and never sees the rewritten query


def test_a_rewrite_that_does_not_lift_the_score_stays_abstained_without_an_answer_call(
    engine, setup
):
    groq, row = run(engine, setup, QueryKeyedReranker(original_score=-10.0, other_score=-9.0))

    assert not row["gate_passed"] and row["outcome"] == "no_relevant_context"
    assert not row["gold_hit"]
    assert len(groq.requests) == 1  # only the rewrite call: the gate stopped it
    assert row["real_generation_calls"] == 0