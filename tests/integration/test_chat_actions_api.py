"""POST /chat for actions: the same endpoint, the same idempotency, a new kind of reply.

The flow itself is tested in test_actions.py. These tests check what only the HTTP layer adds:
the status codes and the reply a client sees, a replay that reads the stored result instead of
planning or running anything again, and a crash that ends in a stored FAILED run.
"""

import json

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.fake import FakeLLM
from app.orchestrator import actions
from app.orchestrator.intent import OUT_OF_SCOPE_MESSAGE
from app.orchestrator.runner import INTERNAL_ERROR_MESSAGE, Pipeline
from app.policy import replies
from app.policy.engine import OWN_ACCOUNT_ONLY
from app.policy.sim import seed_sim
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
KEY = "action-key-0001"


def plan(tool, **args):
    return json.dumps({"tool": tool, "args": args})


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def chat(auth_client, engine):
    """Returns start(script) -> (client, llm): the real app with a scripted model."""
    seed_sim(engine)

    def start(script):
        llm = FakeLLM(script)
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
        overrides[get_request_limiter] = lambda: RequestLimiter(100, 60)
        return auth_client, llm

    return start


def headers_for(client, email, key=KEY):
    login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return {
        "Authorization": f"Bearer {login.json()['access_token']}",
        "Idempotency-Key": key,
    }


def post(client, headers, question):
    return client.post("/chat", json={"question": question}, headers=headers)


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def test_an_allowed_action_is_done_in_one_request_and_a_replay_repeats_it_exactly(chat, engine):
    client, llm = chat([plan("create_ticket", summary="Laptop", description="Will not boot")])
    alice = headers_for(client, "alice@demo.local")

    first = post(client, alice, "Create a ticket: my laptop will not boot")

    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "SUCCEEDED"
    assert body["reply"]["status"] == "done"
    assert body["reply"]["action"]["tool"] == "create_ticket"
    assert "outcome" not in body and "outcome" not in body["reply"]

    replay = post(client, alice, "Create a ticket: my laptop will not boot")

    assert replay.status_code == 200 and replay.json() == body
    assert len(llm.calls) == 1  # the planner ran once, never again
    assert count(engine, "tickets") == 1 and count(engine, "tool_invocations") == 1


def test_a_request_that_needs_approval_answers_awaiting_and_a_replay_creates_no_second_one(
    chat, engine
):
    client, llm = chat([plan("unlock_account")])
    alice = headers_for(client, "alice@demo.local")

    first = post(client, alice, "Unlock my account")

    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "AWAITING_APPROVAL"
    assert body["reply"] == replies.pending_reply()

    replay = post(client, alice, "Unlock my account")

    assert replay.status_code == 200 and replay.json() == body
    assert len(llm.calls) == 1
    assert count(engine, "approvals") == 1 and count(engine, "tool_invocations") == 1
    with engine.connect() as conn:
        locked = conn.execute(text("SELECT locked FROM sim_accounts WHERE username = 'alice'"))
    assert locked.scalar() is True  # nothing has happened to the account


def test_a_refused_action_is_a_normal_200_with_a_denied_reply(chat, engine):
    client, _ = chat([plan("unlock_account", username="bob")])
    alice = headers_for(client, "alice@demo.local")

    response = post(client, alice, "Unlock bob")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ABSTAINED"
    assert body["reply"] == replies.denied_reply(OWN_ACCOUNT_ONLY)
    assert count(engine, "approvals") == 0 and count(engine, "tool_invocations") == 0


def test_small_talk_gets_the_fixed_reply_and_costs_no_model_call(chat):
    client, llm = chat([])

    response = post(client, headers_for(client, "alice@demo.local"), "hello")

    assert response.status_code == 200
    assert response.json()["status"] == "ABSTAINED"
    assert response.json()["reply"]["message"] == OUT_OF_SCOPE_MESSAGE
    assert llm.calls == []


def test_two_users_with_the_same_key_each_get_their_own_request(chat, engine):
    client, _ = chat([plan("unlock_account"), plan("unlock_account")])

    alice = post(client, headers_for(client, "alice@demo.local"), "Unlock my account")
    bob = post(client, headers_for(client, "bob@demo.local"), "Unlock my account")

    assert alice.json()["run_id"] != bob.json()["run_id"]
    assert count(engine, "approvals") == 2


def test_a_crash_in_the_flow_answers_500_and_the_replay_reads_the_stored_failure(
    chat, engine, monkeypatch
):
    def boom(*args, **kwargs):
        raise RuntimeError("secret question text")

    monkeypatch.setattr(actions, "decision_for", boom)
    client, llm = chat([plan("unlock_account")])
    alice = headers_for(client, "alice@demo.local")

    first = post(client, alice, "Unlock my account")

    assert first.status_code == 500
    assert first.json() == {"detail": INTERNAL_ERROR_MESSAGE}
    assert "secret" not in first.text

    replay = post(client, alice, "Unlock my account")  # same key: reads the stored run

    assert replay.status_code == 200
    assert replay.json()["status"] == "FAILED"
    assert replay.json()["reply"]["message"] == INTERNAL_ERROR_MESSAGE
    assert len(llm.calls) == 1  # nothing was planned a second time