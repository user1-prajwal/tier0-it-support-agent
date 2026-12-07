"""GET /runs and GET /runs/{id}: a person reads their own runs and the steps behind them.

The runs page (Phase 5) is built on these. The rule that matters is the same as for documents and
approvals: a run is only ever shown to the person who made it, and someone else's run looks
exactly like a run that does not exist (BRIEF section 11, "insecure direct object reference").
"""

import json

import pytest
from sqlalchemy import text

from app.api.chat import get_pipeline, get_request_limiter
from app.auth.ratelimit import RequestLimiter
from app.llm.fake import FakeLLM
from app.orchestrator.runner import Pipeline
from app.policy import replies
from app.policy.sim import seed_sim
from app.retrieval.embedder import HashEmbedder

PASSWORD = "password-for-tests"
ALICE, BOB = "alice@demo.local", "bob@demo.local"
UNLOCK = json.dumps({"tool": "unlock_account", "args": {}})

RUN_KEYS = {
    "id",
    "question",
    "status",
    "outcome",
    "reply",
    "request_id",
    "provider",
    "model",
    "total_tokens",
    "started_at",
    "finished_at",
    "steps",
}
STEP_KEYS = {
    "seq",
    "step_type",
    "input_summary",
    "output_summary",
    "latency_ms",
    "tokens_in",
    "tokens_out",
    "provider",
    "model",
    "trust_class",
    "cached",
    "error",
}


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture
def world(auth_client, engine):
    seed_sim(engine)

    def start(script):
        pipe = Pipeline(
            engine=engine,
            embedder=HashEmbedder(),
            reranker=FixedReranker(),
            llm=FakeLLM(script),
            gate_threshold=-2.757,
            trust_classes={"fake": "local"},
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
    return response.json()["run_id"]


def get(client, email, path):
    return client.get(path, headers=bearer(client, email))


def test_a_person_reads_their_own_run_with_the_steps_that_produced_it(world):
    client = world([UNLOCK])
    run_id = ask(client, ALICE, "Unlock my account", "alice-key-0001")

    response = get(client, ALICE, f"/runs/{run_id}")

    assert response.status_code == 200
    run = response.json()
    assert set(run) == RUN_KEYS  # no idempotency key, no request hash
    assert (run["id"], run["status"], run["question"]) == (
        run_id,
        "AWAITING_APPROVAL",
        "Unlock my account",
    )
    assert run["reply"] == replies.pending_reply()
    assert [s["step_type"] for s in run["steps"]] == [
        "intent",
        "llm",
        "plan",
        "decision",
        "approval",
    ]
    assert [s["seq"] for s in run["steps"]] == [1, 2, 3, 4, 5]
    assert all(set(s) == STEP_KEYS for s in run["steps"])
    llm = run["steps"][1]
    assert (llm["provider"], llm["trust_class"], llm["cached"]) == ("fake", "local", False)
    assert run["steps"][3]["output_summary"] == "NEEDS_APPROVAL"


def test_the_run_shows_its_final_result_once_a_person_has_decided(world):
    client = world([UNLOCK])
    run_id = ask(client, ALICE, "Unlock my account", "alice-key-0001")
    (item,) = get(client, BOB, "/approvals").json()
    decided = client.post(
        f"/approvals/{item['id']}/decision",
        json={"decision": "approve"},
        headers=bearer(client, BOB),
    )
    assert decided.status_code == 200

    run = get(client, ALICE, f"/runs/{run_id}").json()

    assert run["status"] == "SUCCEEDED" and run["finished_at"] is not None
    assert run["reply"]["message"] == "Account alice is unlocked."


def test_someone_elses_run_is_the_same_404_as_a_run_that_does_not_exist(world):
    client = world([UNLOCK])
    run_id = ask(client, ALICE, "Unlock my account", "alice-key-0001")

    someone_elses = get(client, BOB, f"/runs/{run_id}")  # helpdesk, but not the owner
    missing = get(client, BOB, "/runs/999999")

    assert someone_elses.status_code == missing.status_code == 404
    assert someone_elses.json() == missing.json()  # nothing to tell the two apart


def test_the_list_holds_only_my_runs_newest_first(world):
    client = world([UNLOCK])
    first = ask(client, ALICE, "hello", "alice-key-0001")  # small talk: no model call
    second = ask(client, ALICE, "Unlock my account", "alice-key-0002")
    bobs = ask(client, BOB, "hello", "bob-key-00001")

    mine = get(client, ALICE, "/runs").json()
    his = get(client, BOB, "/runs").json()

    assert [r["id"] for r in mine] == [second, first]  # by id: the clock can step backwards
    assert [r["id"] for r in his] == [bobs]
    assert set(mine[0]) == {"id", "question", "status", "outcome", "started_at", "finished_at"}
    assert mine[1]["status"] == "ABSTAINED" and mine[1]["outcome"] == "out_of_scope"


def test_the_list_can_be_shortened_and_its_limit_is_bounded(world):
    client = world([])
    for n in range(3):
        ask(client, ALICE, "hello", f"alice-key-000{n}")

    assert len(get(client, ALICE, "/runs?limit=2").json()) == 2
    assert len(get(client, ALICE, "/runs").json()) == 3
    for bad in ("0", "101", "abc"):
        assert get(client, ALICE, f"/runs?limit={bad}").status_code == 422


def test_a_person_with_no_runs_gets_an_empty_list(world):
    client = world([])

    assert get(client, ALICE, "/runs").json() == []


def test_the_runs_api_needs_a_signed_in_user(world):
    client = world([])

    assert client.get("/runs").status_code == 401
    assert client.get("/runs/1").status_code == 401


def test_a_run_that_is_still_running_has_no_reply_yet(world, engine):
    client = world([])
    run_id = ask(client, ALICE, "hello", "alice-key-0001")
    with engine.begin() as conn:  # put the finished run back to the state of a run in progress
        conn.execute(
            text("UPDATE runs SET status = 'RUNNING', result = NULL WHERE id = :id"), {"id": run_id}
        )

    run = get(client, ALICE, f"/runs/{run_id}").json()

    assert run["status"] == "RUNNING" and run["reply"] is None