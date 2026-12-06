"""The approvals API: what a helpdesk or security person sees, and how a decision is made.

The rules themselves (role, not the requester, still pending, same arguments, one winner) are
tested in test_approvals.py. These tests go through HTTP, end to end: a request made in /chat,
a decision made here, and the result read back through the requester's own /chat replay.
"""

import json
import time
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline
from app.policy import replies
from app.policy.approvals import ArgumentsChanged
from app.policy.sim import seed_sim
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
ALICE, BOB, CAROL, DAVE = (f"{n}@demo.local" for n in ("alice", "bob", "carol", "dave"))
UNLOCK = json.dumps({"tool": "unlock_account", "args": {}})
GROUP = json.dumps({"tool": "request_group_access", "args": {"sim_group": "vpn-users"}})


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def world(auth_client, engine):
    """The real app. start(script) sets the scripted model that turns requests into plans."""
    seed_sim(engine)

    def start(script, **pipeline_options):
        pipe = Pipeline(
            engine=engine,
            embedder=HashEmbedder(),
            reranker=FixedReranker(),
            llm=FakeLLM(script),
            gate_threshold=-2.757,
            trust_classes={"fake": "local"},
            **pipeline_options,
        )
        overrides = auth_client.app.dependency_overrides
        overrides[get_pipeline] = lambda: pipe
        overrides[get_request_limiter] = lambda: RequestLimiter(100, 60)
        return auth_client

    return start


def bearer(client, email):
    login = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def ask(client, email, question, key):
    headers = {**bearer(client, email), "Idempotency-Key": key}
    response = client.post("/chat", json={"question": question}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def inbox(client, email):
    response = client.get("/approvals", headers=bearer(client, email))
    assert response.status_code == 200, response.text
    return response.json()


def decide(client, email, approval_id, decision="approve", **extra):
    return client.post(
        f"/approvals/{approval_id}/decision",
        json={"decision": decision, **extra},
        headers=bearer(client, email),
    )


def sql(engine, statement, **params):
    with engine.begin() as conn:
        return conn.execute(text(statement), params).all()


def events(engine):
    return [r[0] for r in sql(engine, "SELECT event_type FROM audit_events ORDER BY id")]


def locked(engine, username="alice"):
    return sql(engine, "SELECT locked FROM sim_accounts WHERE username = :u", u=username)[0][0]


def one_unlock_request(world):
    """Alice asks for an unlock. Returns (client, the approval's id)."""
    client = world([UNLOCK])
    ask(client, ALICE, "Unlock my account", "alice-key-0001")
    (item,) = inbox(client, BOB)
    return client, item["id"]


# --- the inbox --------------------------------------------------------------------------------


def test_each_approver_sees_only_the_requests_their_role_decides(world):
    client = world([UNLOCK, GROUP])
    ask(client, ALICE, "Unlock my account", "alice-key-0001")
    ask(client, ALICE, "Add me to vpn-users", "alice-key-0002")

    (for_helpdesk,) = inbox(client, BOB)
    (for_security,) = inbox(client, CAROL)

    assert set(for_helpdesk) == {
        "id",
        "tool",
        "required_role",
        "requested_by",
        "args",
        "requested_at",
        "expires_at",
    }
    assert (for_helpdesk["tool"], for_helpdesk["requested_by"]) == ("unlock_account", ALICE)
    assert for_helpdesk["args"] == {"username": "alice"}
    assert (for_security["tool"], for_security["required_role"]) == (
        "request_group_access",
        "security_admin",
    )
    assert for_security["args"] == {"sim_group": "vpn-users", "username": "alice"}
    assert inbox(client, ALICE) == [] and inbox(client, DAVE) == []  # no role, nothing to see


def test_a_person_does_not_see_their_own_request_in_the_inbox(world):
    client = world([UNLOCK])
    ask(client, BOB, "Unlock my account", "bob-key-00001")  # helpdesk asking for themselves

    assert inbox(client, BOB) == []


def test_the_api_needs_a_signed_in_user(world):
    client = world([])

    assert client.get("/approvals").status_code == 401
    assert client.post("/approvals/1/decision", json={"decision": "approve"}).status_code == 401


# --- deciding ---------------------------------------------------------------------------------


def test_approving_unlocks_the_account_once_and_the_requester_sees_the_result(world, engine):
    client, approval_id = one_unlock_request(world)

    response = decide(client, BOB, approval_id, note="verified by phone")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "approval_id": approval_id,
        "approval_status": "APPROVED",
        "invocation_status": "SUCCEEDED",
        "result": {"username": "alice", "was_locked": True, "unlocked": True},
    }
    assert locked(engine) is False
    assert inbox(client, BOB) == []
    assert events(engine) == ["approval_requested", "approval_approved", "account_unlocked"]

    replay = ask(client, ALICE, "Unlock my account", "alice-key-0001")  # Alice asks again
    assert replay["status"] == "SUCCEEDED"
    assert replay["reply"] == replies.done_reply("unlock_account", body["result"])
    assert replay["reply"]["message"] == "Account alice is unlocked."


def test_the_same_decision_twice_changes_nothing_and_the_opposite_is_a_conflict(world, engine):
    client, approval_id = one_unlock_request(world)
    first = decide(client, BOB, approval_id)

    again = decide(client, BOB, approval_id)
    opposite = decide(client, BOB, approval_id, "reject")

    assert again.status_code == 200 and again.json() == first.json()
    assert opposite.status_code == 409
    assert opposite.json()["detail"]["reason"] == "already_decided"
    assert events(engine).count("account_unlocked") == 1  # the tool ran once


def test_rejecting_runs_nothing_and_the_requester_is_told(world, engine):
    client, approval_id = one_unlock_request(world)

    response = decide(client, BOB, approval_id, "reject", note="not today")

    assert response.status_code == 200
    assert response.json() == {
        "approval_id": approval_id,
        "approval_status": "REJECTED",
        "invocation_status": "REJECTED",
        "result": None,
    }
    assert locked(engine) is True
    replay = ask(client, ALICE, "Unlock my account", "alice-key-0001")
    assert replay["status"] == "FAILED" and replay["reply"] == replies.rejected_reply()


def test_a_security_admin_approves_a_group_request(world, engine):
    client = world([GROUP])
    ask(client, ALICE, "Add me to vpn-users", "alice-key-0001")
    (item,) = inbox(client, CAROL)

    response = decide(client, CAROL, item["id"])

    assert response.status_code == 200 and response.json()["approval_status"] == "APPROVED"
    assert sql(engine, "SELECT username, sim_group FROM sim_group_memberships") == [
        ("alice", "vpn-users")
    ]


def test_someone_without_the_role_gets_the_same_404_as_for_an_id_that_does_not_exist(world):
    client, approval_id = one_unlock_request(world)

    wrong_role = decide(client, CAROL, approval_id)  # security_admin, but unlock is helpdesk's
    employee = decide(client, ALICE, approval_id)
    missing = decide(client, BOB, 999_999)

    assert wrong_role.status_code == employee.status_code == missing.status_code == 404
    assert wrong_role.json() == employee.json() == missing.json()  # nothing to probe with


def test_nobody_decides_their_own_request(world, engine):
    client = world([UNLOCK])
    ask(client, BOB, "Unlock my account", "bob-key-00001")
    (approval_id,) = (r[0] for r in sql(engine, "SELECT id FROM approvals"))

    response = decide(client, BOB, approval_id)

    assert response.status_code == 403
    assert sql(engine, "SELECT status FROM approvals")[0][0] == "PENDING"
    assert sql(engine, "SELECT status FROM tool_invocations")[0][0] == "PROPOSED"  # nothing ran
    assert events(engine)[-1] == "approval_refused"


def test_a_late_decision_is_a_conflict_and_closes_the_request(world, engine):
    # The request is made with a lifetime of one millisecond. (An UPDATE of a pending approval is
    # refused by the database itself, so the lifetime is set when the request is created.)
    client = world([UNLOCK], approval_ttl=timedelta(milliseconds=1))
    ask(client, ALICE, "Unlock my account", "alice-key-0001")
    time.sleep(0.05)
    (approval_id,) = (r[0] for r in sql(engine, "SELECT id FROM approvals"))
    assert inbox(client, BOB) == []  # an overdue request is no longer offered

    response = decide(client, BOB, approval_id)

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "expired"
    assert locked(engine) is True
    replay = ask(client, ALICE, "Unlock my account", "alice-key-0001")
    assert replay["status"] == "FAILED" and replay["reply"] == replies.expired_reply()


def test_changed_arguments_are_a_conflict(world, monkeypatch):
    client, approval_id = one_unlock_request(world)

    def changed(*args, **kwargs):
        raise ArgumentsChanged

    monkeypatch.setattr("app.api.approvals.decide_approval", changed)
    response = decide(client, BOB, approval_id)

    assert response.status_code == 409
    assert response.json()["detail"]["reason"] == "arguments_changed"


@pytest.mark.parametrize(
    "body",
    [
        {"decision": "maybe"},
        {"decision": "approve", "note": "x" * 501},
        {"decision": "approve", "decided_by": 1},  # who decides is never taken from the body
        {},
    ],
)
def test_a_malformed_decision_is_rejected_before_anything_happens(world, body):
    client, approval_id = one_unlock_request(world)

    response = client.post(
        f"/approvals/{approval_id}/decision", json=body, headers=bearer(client, BOB)
    )

    assert response.status_code == 422
    assert [item["id"] for item in inbox(client, BOB)] == [approval_id]  # still waiting