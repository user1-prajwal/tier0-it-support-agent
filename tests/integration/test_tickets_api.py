import json
import threading

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.db.tickets import create_ticket
from app.db.users import get_user_by_email
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
KEY = "ticket-key-0001"
BODY = {
    "summary": "VPN keeps dropping",
    "description": "My VPN client disconnects every few minutes.",
    "category": "network",
}


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def api(auth_client, engine):
    """The real app with an EMPTY corpus, so every question abstains and no model is called.

    The questions used here are how-to questions, which the intent rules route to the knowledge
    flow without a model call. A question the rules cannot place would cost a router call.
    """
    llm = FakeLLM([])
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


def bearer(client, email):
    login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def post_ticket(client, headers, key=KEY, **changes):
    return client.post(
        "/tickets", json={**BODY, **changes}, headers={**headers, "Idempotency-Key": key}
    )


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()  # our own constants


def test_an_abstention_only_offers_a_ticket_and_creates_none(api, engine):
    client, llm = api
    alice = bearer(client, "alice@demo.local")

    answer = client.post(
        "/chat",
        json={"question": "How do I stop the office printer catching fire?"},
        headers={**alice, "Idempotency-Key": "chat-key-0001"},
    )

    reply = answer.json()["reply"]
    assert reply["status"] == "abstained" and reply["ticket_offer"] is True
    assert set(reply) == {"status", "message", "citations", "ticket_offer"}  # a flag only
    assert count(engine, "tickets") == 0 and count(engine, "audit_events") == 0
    assert llm.calls == []


def test_a_confirmed_ticket_is_audited_and_a_double_click_creates_one(api, engine):
    client, _ = api
    alice = bearer(client, "alice@demo.local")

    first = post_ticket(client, alice)
    second = post_ticket(client, alice)  # the double click: same key, same body

    assert first.status_code == 201
    assert second.status_code == 200 and second.json() == first.json()
    assert count(engine, "tickets") == 1 and count(engine, "audit_events") == 1

    alice_id = get_user_by_email(engine, "alice@demo.local").id
    with engine.connect() as conn:
        ticket = conn.execute(text("SELECT created_by, status, category FROM tickets")).one()
        audit = conn.execute(
            text("SELECT actor_id, event_type, object_type, object_id, detail FROM audit_events")
        ).one()
    assert (ticket.created_by, ticket.status, ticket.category) == (alice_id, "open", "network")
    assert (audit.actor_id, audit.event_type, audit.object_type) == (
        alice_id,
        "ticket_created",
        "ticket",
    )
    assert audit.object_id == str(first.json()["ticket_id"])
    assert "VPN" not in json.dumps(audit.detail)  # the audit row holds ids, not the ticket text


def test_keys_are_per_user_a_changed_body_is_refused_and_only_your_own_run_can_be_cited(
    api, engine
):
    client, _ = api
    alice = bearer(client, "alice@demo.local")
    bob = bearer(client, "bob@demo.local")

    first = post_ticket(client, alice)
    assert post_ticket(client, alice, summary="Something else entirely").status_code == 422

    bobs = post_ticket(client, bob)  # Bob sends the very same key: his own ticket
    assert bobs.status_code == 201
    assert bobs.json()["ticket_id"] != first.json()["ticket_id"]

    run = client.post(
        "/chat",
        json={"question": "How do I stop the office printer catching fire?"},
        headers={**alice, "Idempotency-Key": "chat-key-0001"},
    ).json()["run_id"]
    assert post_ticket(client, alice, "ticket-key-0002", source_run_id=run).status_code == 201
    assert post_ticket(client, bob, "ticket-key-0003", source_run_id=run).status_code == 404

    assert count(engine, "tickets") == 3


def test_bad_requests_create_nothing(api, engine):
    client, _ = api

    assert client.post("/tickets", json=BODY).status_code == 401  # no token

    alice = bearer(client, "alice@demo.local")
    assert client.post("/tickets", json=BODY, headers=alice).status_code == 400  # no key
    assert post_ticket(client, alice, "short").status_code == 400  # malformed key

    for bad in (
        {"summary": "   "},
        {"description": ""},
        {"summary": "x" * 201},
        {"description": "x" * 4001},
        {"category": "not-a-category"},
        {"created_by": 1},  # an unknown field is an error, never ignored
    ):
        assert post_ticket(client, alice, **bad).status_code == 422, bad

    assert count(engine, "tickets") == 0 and count(engine, "audit_events") == 0


def test_the_audit_log_cannot_be_changed_or_deleted(api, engine):
    client, _ = api
    post_ticket(client, bearer(client, "alice@demo.local"))

    for statement in ("UPDATE audit_events SET event_type = 'edited'", "DELETE FROM audit_events"):
        with pytest.raises(DBAPIError) as raised, engine.begin() as conn:
            conn.execute(text(statement))
        assert "append-only" in str(raised.value)

    assert count(engine, "audit_events") == 1


def test_simultaneous_identical_confirmations_create_one_ticket_and_one_audit_row(
    auth_client, engine
):
    alice_id = get_user_by_email(engine, "alice@demo.local").id
    start = threading.Barrier(8)
    results, errors = [], []

    def click():
        try:
            start.wait()
            results.append(
                create_ticket(
                    engine,
                    created_by=alice_id,
                    summary=BODY["summary"],
                    description=BODY["description"],
                    category=BODY["category"],
                    source_run_id=None,
                    idempotency_key=KEY,
                )
            )
        except Exception as exc:  # collected so the test can fail with the real cause
            errors.append(exc)

    threads = [threading.Thread(target=click) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len({ticket.id for ticket, _ in results}) == 1  # everyone got the same ticket
    assert [created for _, created in results].count(True) == 1  # exactly one request made it
    assert count(engine, "tickets") == 1 and count(engine, "audit_events") == 1


def test_ticket_creation_is_rate_limited_per_user(api, engine):
    client, _ = api
    limiter = RequestLimiter(max_requests=2, window_seconds=60)
    client.app.dependency_overrides[get_request_limiter] = lambda: limiter
    alice = bearer(client, "alice@demo.local")

    assert post_ticket(client, alice, "ticket-key-0001").status_code == 201
    assert post_ticket(client, alice, "ticket-key-0002").status_code == 201
    blocked = post_ticket(client, alice, "ticket-key-0003")
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) >= 1
    assert count(engine, "tickets") == 2

    assert post_ticket(client, bearer(client, "bob@demo.local")).status_code == 201