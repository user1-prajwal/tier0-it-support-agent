import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from app.db.runs import IdempotencyConflict, create_or_get_run, finish_run, hash_request
from app.db.seed import seed_demo_users
from app.db.users import get_credentials

KEY = "6f1d9c52-3a0e-4c3b-9d5e-0a1b2c3d4e5f"
QUESTION = "How do I reset my password?"


@pytest.fixture
def user_ids(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")
    return {
        name: get_credentials(engine, f"{name}@demo.local").user_id for name in ("alice", "bob")
    }


def start(engine, user_id, *, key=KEY, question=QUESTION):
    return create_or_get_run(
        engine,
        user_id=user_id,
        idempotency_key=key,
        question=question,
        request_hash=hash_request({"question": question}),
    )


def count_runs(engine):
    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM runs")).scalar_one()


def test_a_replay_returns_the_original_run_and_its_stored_result(engine, user_ids):
    run, created = start(engine, user_ids["alice"])
    assert created and run.status == "RUNNING"

    replay, created_again = start(engine, user_ids["alice"])  # still running: same run, same status
    assert (replay.id, replay.status, created_again) == (run.id, "RUNNING", False)

    stored = {"answer": "Use the self-service portal [1].", "citations": [1]}
    assert finish_run(engine, run.id, status="SUCCEEDED", outcome="answered", result=stored)
    replay, created_again = start(engine, user_ids["alice"])
    assert (replay.id, replay.status, replay.result, created_again) == (
        run.id,
        "SUCCEEDED",
        stored,
        False,
    )
    assert count_runs(engine) == 1


def test_same_key_with_a_different_body_is_refused_and_changes_nothing(engine, user_ids):
    run, _ = start(engine, user_ids["alice"])
    with pytest.raises(IdempotencyConflict):
        start(engine, user_ids["alice"], question="Something else entirely")
    replay, _ = start(engine, user_ids["alice"])
    assert replay.id == run.id and replay.question == QUESTION and count_runs(engine) == 1


def test_the_same_key_from_another_user_is_independent_and_exposes_nothing(engine, user_ids):
    alice_run, _ = start(engine, user_ids["alice"], question="alice's private question")
    bob_run, bob_created = start(engine, user_ids["bob"], question="bob's own question")
    assert bob_created and bob_run.id != alice_run.id
    assert bob_run.question == "bob's own question"  # nothing of alice's run came back
    assert count_runs(engine) == 2


def test_identical_requests_at_the_same_moment_create_exactly_one_run(engine, user_ids):
    barrier = threading.Barrier(8)

    def call(_):
        barrier.wait()  # release all eight together, so they really race
        return start(engine, user_ids["alice"])

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(call, range(8)))

    assert len({run.id for run, _ in results}) == 1  # everyone got the same run
    assert sum(created for _, created in results) == 1  # exactly one request created it
    assert count_runs(engine) == 1


def test_a_run_can_only_be_finished_once(engine, user_ids):
    run, _ = start(engine, user_ids["alice"])
    first = {"answer": "first"}
    assert finish_run(engine, run.id, status="SUCCEEDED", outcome="answered", result=first)
    assert not finish_run(engine, run.id, status="FAILED", outcome="late", result={"x": 1})
    replay, _ = start(engine, user_ids["alice"])
    assert (replay.status, replay.result) == ("SUCCEEDED", first)