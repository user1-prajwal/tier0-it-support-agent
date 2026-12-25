"""Housekeeping for the approval flow (BRIEF section 8: expiry sweep and UNCERTAIN recovery).

What these tests pin down:
  * the sweep expires overdue PENDING approvals exactly like a late decision does, touches nothing
    else, is safe to run twice, and cannot double-expire when it races a late decision;
  * recovery marks an EXECUTING invocation that has been stuck too long as UNCERTAIN, fails its
    run, audits it, and NEVER runs the tool again;
  * if the original worker is in fact still alive, its change is rolled back rather than landing
    after the record already says "uncertain".

Every test uses the real database. Nothing here calls a model.
"""

import threading
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.db.runs import create_or_get_run
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.policy import executor, replies
from app.policy.approvals import (
    APPROVE,
    AlreadyDecided,
    decide_approval,
    expire_pending_approvals,
    request_approval,
)
from app.policy.executor import LostClaim, execute_allowed
from app.policy.recovery import recover_stuck_invocations
from app.policy.sim import seed_sim

DAY = timedelta(hours=24)
TICKET = {"summary": "VPN keeps dropping", "description": "Disconnects.", "category": "network"}
EVERYTHING = timedelta(0)  # "stuck for at least no time at all": picks up every EXECUTING row


@pytest.fixture
def w(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")
    seed_sim(engine)
    names = ("alice", "bob")
    return SimpleNamespace(**{n: get_user_by_email(engine, f"{n}@demo.local") for n in names})


def new_run(engine, user, tag="a"):
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=f"sweep-{tag}-{user.id}-0001",
        question="a question",
        request_hash=f"hash-{tag}",
    )
    return run.id


def ask_unlock(engine, w, tag, ttl):
    run = new_run(engine, w.alice, tag)
    approval = request_approval(
        engine, w.alice, run, "unlock_account", {"username": "alice"}, ttl=ttl
    )
    return run, approval


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def audit(engine):
    found = rows(engine, "SELECT event_type, actor_id FROM audit_events ORDER BY id")
    return [(r.event_type, r.actor_id) for r in found]


def status_of(engine, table, row_id):
    return rows(engine, f"SELECT status FROM {table} WHERE id = :id", id=row_id)[0][0]


def alice_is_locked(engine):
    return rows(engine, "SELECT locked FROM sim_accounts WHERE username = 'alice'")[0][0]


def run_row(engine, run):
    return rows(engine, "SELECT status, outcome FROM runs WHERE id = :id", id=run)[0]


# --- the expiry sweep -------------------------------------------------------------------------


def test_the_sweep_expires_overdue_requests_and_leaves_the_rest(engine, w, make_overdue):
    old_run, overdue = ask_unlock(engine, w, "old", ttl=DAY)
    fresh_run, waiting = ask_unlock(engine, w, "new", ttl=DAY)
    make_overdue(overdue.id)

    assert expire_pending_approvals(engine) == 1

    assert status_of(engine, "approvals", overdue.id) == "EXPIRED"
    assert status_of(engine, "tool_invocations", overdue.invocation_id) == "EXPIRED"
    assert tuple(run_row(engine, old_run)) == ("FAILED", "approval_expired")
    assert ("approval_expired", None) in audit(engine)  # the system acted, not a person
    assert status_of(engine, "approvals", waiting.id) == "PENDING"
    assert tuple(run_row(engine, fresh_run)) == ("AWAITING_APPROVAL", None)
    assert alice_is_locked(engine)  # a sweep never executes anything


def test_sweeping_again_changes_nothing_more(engine, w, make_overdue):
    _, overdue = ask_unlock(engine, w, "old", ttl=DAY)
    make_overdue(overdue.id)
    assert expire_pending_approvals(engine) == 1

    assert expire_pending_approvals(engine) == 0

    assert [e for e, _ in audit(engine)].count("approval_expired") == 1


def test_the_sweep_ignores_requests_that_were_already_decided(engine, w):
    _, approval = ask_unlock(engine, w, "decided", ttl=timedelta(seconds=1))
    decide_approval(engine, w.bob, approval.id, APPROVE)  # decided well inside its lifetime
    time.sleep(1.2)  # now its expiry time has passed, but it is not PENDING any more

    assert expire_pending_approvals(engine) == 0

    assert status_of(engine, "approvals", approval.id) == "APPROVED"
    assert not alice_is_locked(engine)  # and it stays executed


def test_a_sweep_racing_a_late_decision_expires_the_request_once(engine, w, make_overdue):
    run, approval = ask_unlock(engine, w, "race", ttl=DAY)
    make_overdue(approval.id)
    start = threading.Barrier(2)
    found = {}

    def sweep():
        start.wait()
        found["swept"] = expire_pending_approvals(engine)

    def late_decision():
        start.wait()
        try:
            decide_approval(engine, w.bob, approval.id, APPROVE)
        except AlreadyDecided as exc:
            found["reason"] = exc.reason

    threads = [threading.Thread(target=sweep), threading.Thread(target=late_decision)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert found["reason"] == "expired"  # the late decision is told so either way
    assert found["swept"] in (0, 1)  # 1 if the sweep won the compare-and-set, 0 if the decision did
    assert [e for e, _ in audit(engine)].count("approval_expired") == 1
    assert status_of(engine, "approvals", approval.id) == "EXPIRED"
    assert tuple(run_row(engine, run)) == ("FAILED", "approval_expired")
    assert alice_is_locked(engine)


# --- recovery of a stuck EXECUTING invocation -------------------------------------------------


def stuck_ticket(engine, w, monkeypatch):
    """A create_ticket whose process 'died' after EXECUTING. Returns (run id, calls list)."""
    calls = []

    def dies(conn, ctx, args):
        calls.append(1)
        raise SystemExit  # stands in for the process being killed

    monkeypatch.setitem(executor.TOOLS, "create_ticket", dies)
    run = new_run(engine, w.alice)
    with pytest.raises(SystemExit):
        execute_allowed(engine, w.alice, run, "create_ticket", TICKET)
    return run, calls


def test_a_stuck_invocation_becomes_uncertain_and_is_never_run_again(engine, w, monkeypatch):
    run, calls = stuck_ticket(engine, w, monkeypatch)

    assert recover_stuck_invocations(engine, older_than=EVERYTHING) == 1

    invocation = rows(engine, "SELECT id, status, finished_at FROM tool_invocations")[0]
    assert invocation.status == "UNCERTAIN" and invocation.finished_at is not None
    assert tuple(run_row(engine, run)) == ("FAILED", "execution_uncertain")
    assert rows(engine, "SELECT result FROM runs")[0][0] == replies.uncertain_reply()
    assert audit(engine) == [("invocation_uncertain", None)]

    again = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)  # a retry
    assert (again.status, again.ran) == ("UNCERTAIN", False)
    assert calls == [1]  # the tool ran once, in the crashed attempt, and never again
    assert rows(engine, "SELECT count(*) FROM tickets")[0][0] == 0


def test_recovery_leaves_a_recent_invocation_alone_and_a_second_run_finds_nothing(
    engine, w, monkeypatch
):
    stuck_ticket(engine, w, monkeypatch)

    assert recover_stuck_invocations(engine, older_than=timedelta(hours=1)) == 0  # maybe alive
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "EXECUTING"

    assert recover_stuck_invocations(engine, older_than=EVERYTHING) == 1
    assert recover_stuck_invocations(engine, older_than=EVERYTHING) == 0
    assert [e for e, _ in audit(engine)].count("invocation_uncertain") == 1


def test_recovery_leaves_finished_invocations_alone(engine, w):
    run = new_run(engine, w.alice)
    execute_allowed(engine, w.alice, run, "check_service_status", {"service": "vpn"})

    assert recover_stuck_invocations(engine, older_than=EVERYTHING) == 0

    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "SUCCEEDED"


def test_an_approved_action_that_got_stuck_ends_uncertain_and_the_decision_stays(
    engine, w, monkeypatch
):
    calls = []

    def dies(conn, ctx, args):
        calls.append(1)
        raise SystemExit

    monkeypatch.setitem(executor.APPROVED_TOOLS, "unlock_account", dies)
    run, approval = ask_unlock(engine, w, "stuck", ttl=DAY)
    with pytest.raises(SystemExit):
        decide_approval(engine, w.bob, approval.id, APPROVE)

    assert recover_stuck_invocations(engine, older_than=EVERYTHING) == 1

    assert status_of(engine, "approvals", approval.id) == "APPROVED"  # a decision is never revised
    assert tuple(run_row(engine, run)) == ("FAILED", "execution_uncertain")
    again = decide_approval(engine, w.bob, approval.id, APPROVE)  # the same approver clicks again
    assert (again.invocation_status, again.ran) == ("UNCERTAIN", False)
    assert calls == [1] and alice_is_locked(engine)


def test_a_worker_that_is_still_alive_cannot_land_its_change_after_uncertain(engine, w):
    # Another process decides this invocation is stuck while the worker is still inside the tool.
    # The worker's result must not be accepted, and its half-done change must be rolled back.
    recovered = []

    def slow_tool(conn, ctx, args):
        conn.execute(
            text(
                "INSERT INTO tickets (created_by, summary, description, category, idempotency_key) "
                "VALUES (:u, 's', 'd', 'other', 'live-worker-key-0001')"
            ),
            {"u": ctx.actor_id},
        )
        recovered.append(recover_stuck_invocations(engine, older_than=EVERYTHING))
        return {"done": True}

    original = executor.TOOLS["create_ticket"]
    executor.TOOLS["create_ticket"] = slow_tool
    try:
        run = new_run(engine, w.alice)
        with pytest.raises(LostClaim):
            execute_allowed(engine, w.alice, run, "create_ticket", TICKET)
    finally:
        executor.TOOLS["create_ticket"] = original

    assert recovered == [1]
    assert rows(engine, "SELECT count(*) FROM tickets")[0][0] == 0  # rolled back with the worker
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "UNCERTAIN"
    assert tuple(run_row(engine, run)) == ("FAILED", "execution_uncertain")
    assert [e for e, _ in audit(engine)] == ["invocation_uncertain"]