"""Approvals for state-changing tools (BRIEF section 8, T2): request, approve, reject, expire.

What these tests pin down:
  * nothing runs until a DIFFERENT person who holds the required role approves;
  * the five decision-time checks: role, not the requester, still pending and not expired, the
    arguments are the ones that were approved, and the decision is audited;
  * a decision is one compare-and-set: of two racing decisions exactly one wins;
  * repeating a decision returns the stored result, the opposite decision is refused;
  * a rejected or expired request runs nothing and ends the run as FAILED;
  * approving a group request changes only the simulated tables, never what anyone may read.

Every test uses the real database. Nothing here calls a model.
"""

import json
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
    REJECT,
    AlreadyDecided,
    ApprovalNotFound,
    ArgumentsChanged,
    NotApprovable,
    SelfApproval,
    decide_approval,
    request_approval,
)
from app.policy.executor import ActionConflict, execute_allowed
from app.policy.keys import args_hash
from app.policy.sim import seed_sim
from app.policy.tools import REGISTRY, T2

DAY = timedelta(hours=24)
UNLOCK_ALICE = {"username": "alice"}
TRIGGER = "tool_invocations_state_machine"  # a literal of ours, never user input


@pytest.fixture
def w(engine, clean_db):
    """The demo users, one extra helpdesk agent (frank), and the simulated directory."""
    seed_demo_users(engine, "password-for-tests")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO users (email, display_name, password_hash, role) "
                "VALUES ('frank@demo.local', 'Frank', 'x', 'helpdesk')"
            )
        )
    seed_sim(engine)
    names = ("alice", "bob", "carol", "erin", "frank")
    return SimpleNamespace(**{n: get_user_by_email(engine, f"{n}@demo.local") for n in names})


def new_run(engine, user, tag="a"):
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=f"approvals-{tag}-{user.id}-0001",
        question="a question",
        request_hash=f"hash-{tag}",
    )
    return run.id


def request(engine, user, run, tool="unlock_account", args=None, ttl=DAY):
    return request_approval(
        engine, user, run, tool, UNLOCK_ALICE if args is None else args, ttl=ttl
    )


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def count(engine, table):
    # `table` is always a literal written in this file.
    return rows(engine, f"SELECT count(*) FROM {table}")[0][0]


def audit(engine):
    found = rows(engine, "SELECT event_type, actor_id FROM audit_events ORDER BY id")
    return [(r.event_type, r.actor_id) for r in found]


def alice_is_locked(engine):
    return rows(engine, "SELECT locked FROM sim_accounts WHERE username = 'alice'")[0][0]


def run_row(engine, run):
    return rows(engine, "SELECT * FROM runs WHERE id = :id", id=run)[0]


def approval_row(engine, approval_id):
    return rows(engine, "SELECT * FROM approvals WHERE id = :id", id=approval_id)[0]


def snapshot(engine):
    """What anyone may read in Tier0: the group links and the document access list."""
    return (
        rows(engine, "SELECT user_id, group_id FROM user_groups ORDER BY 1, 2"),
        rows(engine, "SELECT document_id, group_id FROM document_acl ORDER BY 1, 2"),
    )


# --- asking for an approval -------------------------------------------------------------------


def test_a_request_creates_a_pending_approval_and_executes_nothing(engine, w):
    run = new_run(engine, w.alice)

    approval = request(engine, w.alice, run)

    assert (approval.status, approval.required_role, approval.created) == (
        "PENDING",
        "helpdesk",
        True,
    )
    assert approval.requested_by == w.alice.id and approval.tool == "unlock_account"
    invocation = rows(engine, "SELECT * FROM tool_invocations")[0]
    assert (invocation.status, invocation.args) == ("PROPOSED", UNLOCK_ALICE)
    row = approval_row(engine, approval.id)
    assert row.args_hash == invocation.args_hash == args_hash(UNLOCK_ALICE)
    assert rows(engine, "SELECT expires_at - created_at = interval '24 hours' FROM approvals")[0][0]
    assert run_row(engine, run).status == "AWAITING_APPROVAL"
    assert audit(engine) == [("approval_requested", w.alice.id)]
    assert alice_is_locked(engine)  # asking changed nothing


def test_asking_again_for_the_same_run_finds_the_same_approval(engine, w):
    run = new_run(engine, w.alice)
    first = request(engine, w.alice, run)

    again = request(engine, w.alice, run)

    assert (again.id, again.created) == (first.id, False)
    assert count(engine, "approvals") == 1 and count(engine, "tool_invocations") == 1
    assert count(engine, "audit_events") == 1


def test_only_a_tool_that_needs_approval_can_be_requested(engine, w):
    run = new_run(engine, w.alice)

    with pytest.raises(NotApprovable) as read_only:
        request(engine, w.alice, run, "check_service_status", {"service": "vpn"})
    with pytest.raises(NotApprovable) as someone_else:  # an employee may only ask for themselves
        request(engine, w.alice, run, args={"username": "bob"})

    assert read_only.value.decision.kind == "ALLOW"
    assert someone_else.value.decision.kind == "DENY"
    assert count(engine, "approvals") == 0 and count(engine, "tool_invocations") == 0
    assert run_row(engine, run).status == "RUNNING"


def test_a_group_request_is_bound_to_the_requester_by_code_not_by_the_model(engine, w):
    run = new_run(engine, w.alice)

    approval = request(engine, w.alice, run, "request_group_access", {"sim_group": "vpn-users"})

    assert approval.required_role == "security_admin"
    stored = rows(engine, "SELECT args FROM tool_invocations")[0][0]
    assert stored == {"sim_group": "vpn-users", "username": "alice"}


def test_a_run_that_already_carries_another_action_cannot_ask_for_approval(engine, w):
    run = new_run(engine, w.alice)
    execute_allowed(engine, w.alice, run, "check_service_status", {"service": "vpn"})

    with pytest.raises(ActionConflict):
        request(engine, w.alice, run)

    assert count(engine, "approvals") == 0


# --- approving --------------------------------------------------------------------------------


def test_a_helpdesk_approval_unlocks_the_account_and_finishes_the_run(engine, w):
    run = new_run(engine, w.alice)
    approval = request(engine, w.alice, run)

    out = decide_approval(engine, w.bob, approval.id, APPROVE)

    assert (out.approval_status, out.invocation_status, out.ran) == ("APPROVED", "SUCCEEDED", True)
    assert out.result == {"username": "alice", "was_locked": True, "unlocked": True}
    row = approval_row(engine, approval.id)
    assert (row.status, row.decided_by) == ("APPROVED", w.bob.id) and row.decided_at is not None
    assert not alice_is_locked(engine)
    finished = run_row(engine, run)
    assert (finished.status, finished.outcome) == ("SUCCEEDED", "action_executed")
    assert finished.finished_at is not None
    assert finished.result == replies.done_reply("unlock_account", out.result)
    assert audit(engine) == [
        ("approval_requested", w.alice.id),
        ("approval_approved", w.bob.id),
        ("account_unlocked", w.bob.id),
    ]


def test_approving_a_group_request_changes_only_the_simulated_memberships(engine, w):
    run = new_run(engine, w.alice)
    approval = request(engine, w.alice, run, "request_group_access", {"sim_group": "vpn-users"})
    before = snapshot(engine)

    out = decide_approval(engine, w.carol, approval.id, APPROVE)

    assert out.invocation_status == "SUCCEEDED"
    members = rows(engine, "SELECT username, sim_group FROM sim_group_memberships")
    assert [tuple(m) for m in members] == [("alice", "vpn-users")]
    assert snapshot(engine) == before  # what anyone may read in Tier0 is untouched
    assert before[0]  # and the snapshot was not empty, so the comparison means something


def test_repeating_the_same_decision_returns_the_stored_result_and_runs_nothing_twice(engine, w):
    approval = request(engine, w.alice, new_run(engine, w.alice))
    first = decide_approval(engine, w.bob, approval.id, APPROVE)

    again = decide_approval(engine, w.bob, approval.id, APPROVE)

    assert (again.approval_status, again.invocation_status, again.ran) == (
        "APPROVED",
        "SUCCEEDED",
        False,
    )
    assert again.result == first.result
    assert [e for e, _ in audit(engine)].count("account_unlocked") == 1
    assert [e for e, _ in audit(engine)].count("approval_approved") == 1


# --- the decision-time checks -----------------------------------------------------------------


@pytest.mark.parametrize("who", ["carol", "alice", "erin"])
def test_only_someone_with_the_required_role_can_decide(engine, w, who):
    # carol is a security admin, alice an employee, erin deactivated: none is a helpdesk agent.
    approval = request(engine, w.alice, new_run(engine, w.alice))

    for decision in (APPROVE, REJECT):
        with pytest.raises(ApprovalNotFound):  # the same answer as for an id that does not exist
            decide_approval(engine, getattr(w, who), approval.id, decision)

    assert approval_row(engine, approval.id).status == "PENDING"
    assert alice_is_locked(engine)


def test_an_approval_that_does_not_exist_is_not_found(engine, w):
    with pytest.raises(ApprovalNotFound):
        decide_approval(engine, w.bob, 999999, APPROVE)


def test_the_requester_cannot_approve_their_own_request(engine, w):
    # bob is helpdesk, so he holds the role and may ask to unlock alice. He still cannot approve it.
    approval = request(engine, w.bob, new_run(engine, w.bob))

    with pytest.raises(SelfApproval):
        decide_approval(engine, w.bob, approval.id, APPROVE)
    with pytest.raises(SelfApproval):  # and rejecting your own request is not a way around it
        decide_approval(engine, w.bob, approval.id, REJECT)

    assert approval_row(engine, approval.id).status == "PENDING"
    assert alice_is_locked(engine)
    refusals = rows(
        engine, "SELECT actor_id, detail FROM audit_events WHERE event_type = 'approval_refused'"
    )
    assert [(r.actor_id, r.detail["reason"]) for r in refusals] == [(w.bob.id, "own_request")] * 2

    # Another helpdesk agent can decide it.
    assert decide_approval(engine, w.frank, approval.id, APPROVE).invocation_status == "SUCCEEDED"


def test_arguments_changed_after_the_request_are_refused(engine, w):
    approval = request(engine, w.alice, new_run(engine, w.alice))
    # The schema normally forbids this edit (trigger). Switch the trigger off inside one
    # transaction to get a row whose arguments no longer match the approval's stored fingerprint.
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE tool_invocations DISABLE TRIGGER {TRIGGER}"))
        conn.execute(
            text("UPDATE tool_invocations SET args = CAST(:args AS jsonb)"),
            {"args": json.dumps({"username": "bob"})},
        )
        conn.execute(text(f"ALTER TABLE tool_invocations ENABLE TRIGGER {TRIGGER}"))

    with pytest.raises(ArgumentsChanged):
        decide_approval(engine, w.bob, approval.id, APPROVE)

    assert approval_row(engine, approval.id).status == "PENDING"
    assert alice_is_locked(engine)
    reasons = rows(engine, "SELECT detail FROM audit_events WHERE event_type = 'approval_refused'")
    assert [r.detail["reason"] for r in reasons] == ["arguments_changed"]


# --- rejecting and expiring -------------------------------------------------------------------


def test_a_rejection_runs_nothing_and_fails_the_run_with_a_clear_outcome(engine, w):
    run = new_run(engine, w.alice)
    approval = request(engine, w.alice, run)

    out = decide_approval(engine, w.bob, approval.id, REJECT, note="not today")

    assert (out.approval_status, out.invocation_status, out.ran) == ("REJECTED", "REJECTED", False)
    row = approval_row(engine, approval.id)
    assert (row.status, row.decided_by, row.decision_note) == ("REJECTED", w.bob.id, "not today")
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "REJECTED"
    finished = run_row(engine, run)
    assert (finished.status, finished.outcome) == ("FAILED", "approval_rejected")
    assert finished.result == replies.rejected_reply()
    assert alice_is_locked(engine)
    assert audit(engine)[-1] == ("approval_rejected", w.bob.id)
    detail = rows(engine, "SELECT detail::text FROM audit_events ORDER BY id DESC LIMIT 1")[0][0]
    assert "not today" not in detail  # the approver's free text stays in the approval row only


def test_repeating_a_decision_is_fine_but_the_opposite_decision_is_refused(engine, w):
    rejected = request(engine, w.alice, new_run(engine, w.alice, "r"))
    decide_approval(engine, w.bob, rejected.id, REJECT)
    approved = request(engine, w.alice, new_run(engine, w.alice, "a"))
    decide_approval(engine, w.bob, approved.id, APPROVE)

    again = decide_approval(engine, w.bob, rejected.id, REJECT)
    assert (again.approval_status, again.ran) == ("REJECTED", False)

    with pytest.raises(AlreadyDecided) as late_approve:
        decide_approval(engine, w.bob, rejected.id, APPROVE)  # a rejection is never revived
    with pytest.raises(AlreadyDecided):
        decide_approval(engine, w.bob, approved.id, REJECT)  # an executed action cannot be undone
    with pytest.raises(AlreadyDecided):  # a different approver finds it already decided
        decide_approval(engine, w.frank, rejected.id, APPROVE)

    assert late_approve.value.reason == "already_decided"


def test_a_late_decision_expires_the_request_and_runs_nothing(engine, w):
    run = new_run(engine, w.alice)
    approval = request(engine, w.alice, run, ttl=timedelta(milliseconds=1))
    time.sleep(0.05)

    with pytest.raises(AlreadyDecided) as late:
        decide_approval(engine, w.bob, approval.id, APPROVE)

    assert late.value.reason == "expired"
    row = approval_row(engine, approval.id)
    assert (row.status, row.decided_by) == ("EXPIRED", None) and row.decided_at is not None
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "EXPIRED"
    finished = run_row(engine, run)
    assert (finished.status, finished.outcome) == ("FAILED", "approval_expired")
    assert finished.result == replies.expired_reply()
    assert alice_is_locked(engine)
    assert audit(engine)[-1] == ("approval_expired", None)  # the system acted, not a person

    with pytest.raises(AlreadyDecided) as still:  # every later decision gets the same answer
        decide_approval(engine, w.bob, approval.id, REJECT)
    assert still.value.reason == "expired"

    fresh = request(engine, w.alice, new_run(engine, w.alice, "again"))  # a new request works
    assert fresh.id != approval.id and fresh.status == "PENDING"


# --- races, crashes and failures --------------------------------------------------------------


def test_eight_simultaneous_approvals_by_one_person_run_the_tool_exactly_once(engine, w):
    approval = request(engine, w.alice, new_run(engine, w.alice))
    start = threading.Barrier(8)
    outcomes, errors = [], []

    def click():
        try:
            start.wait()
            outcomes.append(decide_approval(engine, w.bob, approval.id, APPROVE))
        except Exception as exc:  # collected so the test can fail with the real cause
            errors.append(exc)

    threads = [threading.Thread(target=click) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert [o.ran for o in outcomes].count(True) == 1
    assert {o.approval_status for o in outcomes} == {"APPROVED"}
    assert {o.invocation_status for o in outcomes} <= {"EXECUTING", "SUCCEEDED"}
    assert [e for e, _ in audit(engine)].count("account_unlocked") == 1
    assert count(engine, "tool_invocations") == 1 and not alice_is_locked(engine)


def test_an_approval_and_a_rejection_racing_each_other_produce_one_clean_outcome(engine, w):
    approval = request(engine, w.alice, new_run(engine, w.alice))
    start = threading.Barrier(2)
    results = {}

    def go(name, user, decision):
        start.wait()
        try:
            results[name] = decide_approval(engine, user, approval.id, decision)
        except AlreadyDecided as exc:
            results[name] = exc

    threads = [
        threading.Thread(target=go, args=("approve", w.bob, APPROVE)),
        threading.Thread(target=go, args=("reject", w.frank, REJECT)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    losers = [r for r in results.values() if isinstance(r, AlreadyDecided)]
    assert len(losers) == 1  # exactly one decision won the compare-and-set
    final = approval_row(engine, approval.id).status
    assert final in ("APPROVED", "REJECTED")
    assert alice_is_locked(engine) == (final == "REJECTED")  # unlocked if and only if approved
    expected = {"APPROVED": "SUCCEEDED", "REJECTED": "REJECTED"}[final]
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == expected


def test_a_crash_after_approval_leaves_executing_and_a_retry_does_not_run_it_again(
    engine, w, monkeypatch
):
    calls = []

    def dies(conn, ctx, args):
        calls.append(1)
        raise SystemExit  # stands in for the process being killed

    monkeypatch.setitem(executor.APPROVED_TOOLS, "unlock_account", dies)
    run = new_run(engine, w.alice)
    approval = request(engine, w.alice, run)

    with pytest.raises(SystemExit):
        decide_approval(engine, w.bob, approval.id, APPROVE)
    assert approval_row(engine, approval.id).status == "APPROVED"
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "EXECUTING"
    assert run_row(engine, run).status == "AWAITING_APPROVAL"

    retry = decide_approval(engine, w.bob, approval.id, APPROVE)

    assert (retry.invocation_status, retry.ran) == ("EXECUTING", False)
    assert calls == [1] and alice_is_locked(engine)


def test_an_approved_tool_that_fails_is_recorded_and_fails_the_run(engine, w):
    run = new_run(engine, w.bob)
    # "zed" is not an account in the simulated directory, so the unlock cannot work.
    approval = request(engine, w.bob, run, args={"username": "zed"})

    out = decide_approval(engine, w.frank, approval.id, APPROVE)

    assert (out.approval_status, out.invocation_status, out.error) == (
        "APPROVED",
        "FAILED",
        "LookupError",
    )
    finished = run_row(engine, run)
    assert (finished.status, finished.outcome) == ("FAILED", "tool_failed")
    assert finished.result == replies.failed_reply("unlock_account")
    assert audit(engine)[-1] == ("tool_failed", w.frank.id)
    assert alice_is_locked(engine)


# --- the table of approved tools cannot drift from the registry -------------------------------


def test_the_approved_tools_are_exactly_the_t2_tools_of_the_registry():
    assert set(executor.APPROVED_TOOLS) == {n for n, s in REGISTRY.items() if s.tier == T2}
    assert not set(executor.APPROVED_TOOLS) & set(executor.TOOLS)