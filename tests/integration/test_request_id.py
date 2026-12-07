"""A request id follows a request into the run and the audit rows (BRIEF section 13).

The unit tests (tests/unit/test_observability.py) cover the middleware and the log format by
themselves. These go through the real app and the real database: the id is made by the middleware,
and nothing in /chat or the approvals code passes it along by hand. A request made by Alice and a
decision made by Bob, each with its own id, must leave each person's id on the rows that request
wrote, so one id finds everything that request did.
"""

import json
import re

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline
from app.policy.sim import seed_sim
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
ALICE, BOB = "alice@demo.local", "bob@demo.local"
UNLOCK = json.dumps({"tool": "unlock_account", "args": {}})


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def client(auth_client, engine):
    seed_sim(engine)
    pipe = Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=FixedReranker(),
        llm=FakeLLM([UNLOCK]),
        gate_threshold=-2.757,
        trust_classes={"fake": "local"},
    )
    overrides = auth_client.app.dependency_overrides
    overrides[get_pipeline] = lambda: pipe
    overrides[get_request_limiter] = lambda: RequestLimiter(100, 60)
    return auth_client


def bearer(client, email):
    login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def rows(engine, statement):
    with engine.begin() as conn:
        return conn.execute(text(statement)).all()


def ask(client, request_id=None):
    headers = {**bearer(client, ALICE), "Idempotency-Key": "alice-key-0001"}
    if request_id:
        headers["X-Request-ID"] = request_id
    return client.post("/chat", json={"question": "Unlock my account"}, headers=headers)


def test_the_id_reaches_the_run_and_every_audit_row_without_being_passed_by_hand(client, engine):
    first = ask(client, "req-alice-0001")
    assert first.status_code == 200 and first.headers["x-request-id"] == "req-alice-0001"
    (approval_id,) = (r[0] for r in rows(engine, "SELECT id FROM approvals"))

    decision = client.post(
        f"/approvals/{approval_id}/decision",
        json={"decision": "approve"},
        headers={**bearer(client, BOB), "X-Request-ID": "req-bob-000001"},
    )

    assert decision.status_code == 200 and decision.headers["x-request-id"] == "req-bob-000001"
    assert rows(engine, "SELECT request_id FROM runs") == [("req-alice-0001",)]
    assert rows(engine, "SELECT event_type, request_id FROM audit_events ORDER BY id") == [
        ("approval_requested", "req-alice-0001"),  # written while handling Alice's request
        ("approval_approved", "req-bob-000001"),  # and these two while handling Bob's
        ("account_unlocked", "req-bob-000001"),
    ]


def test_a_request_without_an_id_is_given_one_and_it_is_the_one_stored(client, engine):
    response = ask(client)

    made_up = response.headers["x-request-id"]
    assert re.fullmatch(r"[0-9a-f]{32}", made_up)
    assert rows(engine, "SELECT request_id FROM runs") == [(made_up,)]


@pytest.mark.parametrize("bad", ["short", "x" * 65, "has spaces in it"])
def test_an_odd_id_from_a_client_is_replaced_before_it_can_reach_the_database(client, engine, bad):
    response = ask(client, bad)

    stored = rows(engine, "SELECT request_id FROM runs")[0][0]
    assert stored == response.headers["x-request-id"] != bad


def test_an_error_answer_carries_the_id_too_so_a_failure_can_be_traced(client):
    response = client.get("/approvals")  # no token: 401

    assert response.status_code == 401
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])