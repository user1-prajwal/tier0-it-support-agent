"""Step 9b: the real wiring (provider chain + cache + deadline) with HTTP faked at the transport.

No network and no model download: the Groq server is an httpx.MockTransport, the embedder is the
test HashEmbedder and the reranker gives every candidate the same score.
"""

import json
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.llm_cache import clear_namespace
from app.db.runs import create_or_get_run, hash_request
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.llm.factory import build_llm
from app.orchestrator.runner import answer_question
from app.orchestrator.wiring import build_pipeline
from app.retrieval.embedder import HashEmbedder

GROQ_KEY = "gsk-test-key-not-a-real-key"
QUESTION = "How do I restart the vpn client?"
ANSWER = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


class FakeGroq:
    """Stands in for api.groq.com and remembers every request it received."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.client = httpx.Client(transport=httpx.MockTransport(self._handle))

    def _handle(self, request):
        self.requests.append(request)
        body = {
            "choices": [{"message": {"content": ANSWER}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 15},
        }
        return httpx.Response(200, json=body)


def settings(**overrides):
    options = {"llm_provider": "groq", "groq_api_key": GROQ_KEY, **overrides}
    return Settings(_env_file=None, database_url="postgresql+psycopg://unused", **options)


@pytest.fixture
def demo_users(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")


@pytest.fixture
def vpn_document(add_document):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")


def pipeline_for(engine, groq, *, cache_namespace="live", **setting_overrides):
    s = settings(**setting_overrides)
    stack = build_llm(s, http_client=groq.client)
    return build_pipeline(
        s, engine, HashEmbedder(), FixedReranker(), stack, cache_namespace=cache_namespace
    )


def ask(engine, pipe, email, question=QUESTION):
    user = get_user_by_email(engine, email)
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        question=question,
        request_hash=hash_request({"question": question}),
    )
    public = answer_question(pipe, user, run)
    return public, run


def llm_steps(engine, run_id):
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT provider, trust_class, cached, tokens_in FROM run_steps "
                "WHERE run_id = :id AND step_type = 'llm' ORDER BY seq"
            ),
            {"id": run_id},
        ).all()
    return [tuple(row) for row in rows]


def test_a_real_chain_answers_a_question_and_traces_it_as_external(
    engine, vpn_document, demo_users
):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq)

    public, run = ask(engine, pipe, "alice@demo.local")

    assert public["status"] == "answered" and public["message"] == "Restart the client [1]."
    assert [c["title"] for c in public["citations"]] == ["VPN guide"]
    assert len(groq.requests) == 1
    assert str(groq.requests[0].url) == "https://api.groq.com/openai/v1/chat/completions"
    assert llm_steps(engine, run.id) == [("groq", "external", False, 120)]


def test_a_secret_pasted_in_the_question_never_reaches_the_provider(
    engine, vpn_document, demo_users
):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq)
    leaky = QUESTION + " my token=" + "abcd1234" * 4

    ask(engine, pipe, "alice@demo.local", leaky)

    assert "abcd1234" not in groq.requests[0].content.decode()


def test_the_same_question_again_is_served_from_the_cache_and_traced_as_local(
    engine, vpn_document, demo_users
):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq)

    ask(engine, pipe, "alice@demo.local")
    public, run = ask(engine, pipe, "alice@demo.local")  # a new run, the same question

    assert public["message"] == "Restart the client [1]."
    assert len(groq.requests) == 1  # the second answer cost no request
    assert llm_steps(engine, run.id) == [("cache", "local", True, 0)]


def test_another_user_asking_the_same_question_is_not_served_from_the_first_users_cache(
    engine, vpn_document, demo_users
):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq)

    ask(engine, pipe, "alice@demo.local")
    ask(engine, pipe, "bob@demo.local")

    assert len(groq.requests) == 2  # the cache is per user


def test_an_evaluation_run_caches_in_its_own_namespace_and_live_clearing_leaves_it_alone(
    engine, vpn_document, demo_users
):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq, cache_namespace="eval")

    ask(engine, pipe, "alice@demo.local")

    with engine.begin() as conn:
        assert conn.execute(text("SELECT DISTINCT namespace FROM llm_cache")).scalars().all() == [
            "eval"
        ]
        assert clear_namespace(conn, "live") == 0  # what a retired document triggers
        assert clear_namespace(conn, "eval") == 1  # what `make eval-clean` does


def test_with_the_cache_off_every_question_reaches_the_provider(engine, vpn_document, demo_users):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq, llm_cache="off")

    ask(engine, pipe, "alice@demo.local")
    ask(engine, pipe, "alice@demo.local")

    assert len(groq.requests) == 2


def test_the_pipeline_takes_its_limits_from_the_settings_and_the_chain(engine):
    groq = FakeGroq()
    pipe = pipeline_for(engine, groq, gate_threshold=-1.5)

    assert pipe.gate_threshold == -1.5
    assert pipe.trust_classes == {"groq": "external"}
    assert pipe.run_deadline_s == 60


def test_chat_answers_503_when_no_provider_is_configured(auth_client):
    """The real get_pipeline, not an override: no key means a clean 503, never a 500."""
    login = auth_client.post(
        "/auth/login", json={"email": "alice@demo.local", "password": "password-for-tests"}
    )
    headers = {
        "Authorization": f"Bearer {login.json()['access_token']}",
        "Idempotency-Key": "key-0001-abcdef",
    }

    response = auth_client.post("/chat", json={"question": QUESTION}, headers=headers)

    assert response.status_code == 503
    assert response.json()["detail"] == "The answer service is not configured."

def test_the_approval_lifetime_comes_from_settings(engine):
    pipe = pipeline_for(engine, FakeGroq(), approval_ttl_hours=2)

    assert pipe.approval_ttl == timedelta(hours=2)