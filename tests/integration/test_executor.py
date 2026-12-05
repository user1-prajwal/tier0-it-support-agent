"""The executor for tools that need no approval (BRIEF section 8: T0 read-only, T1 low-risk write).

What these tests pin down:
  * the executor asks decide() itself and runs only ALLOW, so a T2 tool can never get through here;
  * an action runs at most once: a replay, a retry or eight simultaneous callers produce one
    effect, one audit row and one invocation;
  * the ticket, its audit row and the SUCCEEDED status commit together or not at all;
  * a failure is recorded (FAILED plus an audit row), leaves no half-done change and never
    repeats the user's words;
  * a process that dies after EXECUTING leaves EXECUTING behind and nothing runs a second time.

Every test uses the real database. Nothing here calls a model.
"""

import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.db.runs import create_or_get_run
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.policy import executor
from app.policy.executor import ActionConflict, NotExecutable, UnknownRun, execute_allowed
from app.policy.keys import invocation_key
from app.policy.sim import seed_sim
from app.policy.tools import REGISTRY, T0, T1

TICKET = {
    "summary": "VPN keeps dropping",
    "description": "The client disconnects every few minutes.",
    "category": "network",
}


@pytest.fixture
def w(engine, clean_db):
    """The demo users and the simulated directory (alice's account starts locked)."""
    seed_demo_users(engine, "password-for-tests")
    seed_sim(engine)
    names = ("alice", "bob", "carol", "erin")
    return SimpleNamespace(**{n: get_user_by_email(engine, f"{n}@demo.local") for n in names})


def new_run(engine, user, tag="a"):
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=f"executor-{tag}-{user.id}-0001",
        question="a question",
        request_hash=f"hash-{tag}",
    )
    return run.id


def rows(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def count(engine, table):
    # `table` is always a literal written in this file.
    return rows(engine, f"SELECT count(*) FROM {table}")[0][0]


def audit(engine):
    found = rows(engine, "SELECT event_type, actor_id, object_id FROM audit_events ORDER BY id")
    return [(r.event_type, r.actor_id, r.object_id) for r in found]


# --- T0: read-only tools ----------------------------------------------------------------------


def test_a_status_check_runs_and_is_recorded_on_the_invocation(engine, w):
    run = new_run(engine, w.alice)
    args = {"service": "email"}

    out = execute_allowed(engine, w.alice, run, "check_service_status", args)

    expected = {
        "service": "email",
        "found": True,
        "status": "degraded",
        "note": "Delayed delivery (simulated incident)",
    }
    assert (out.status, out.ran, out.result) == ("SUCCEEDED", True, expected)
    row = rows(engine, "SELECT * FROM tool_invocations")[0]
    assert (row.status, row.result, row.args) == ("SUCCEEDED", expected, args)
    assert row.idempotency_key == invocation_key(run, "check_service_status", args)
    assert row.started_at is not None and row.finished_at is not None
    assert count(engine, "audit_events") == 0  # a read changes nothing, so nothing to audit


def test_an_unknown_service_is_an_answer_not_an_error(engine, w):
    run = new_run(engine, w.alice)

    out = execute_allowed(engine, w.alice, run, "check_service_status", {"service": "mainframe"})

    assert (out.status, out.result) == ("SUCCEEDED", {"service": "mainframe", "found": False})


def test_an_employee_can_read_their_own_account_and_a_helpdesk_agent_anyones(engine, w):
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO sim_group_memberships (username, sim_group) "
                "VALUES ('alice', 'vpn-users')"
            )
        )

    own = execute_allowed(
        engine, w.alice, new_run(engine, w.alice), "get_account_status", {"username": "alice"}
    )
    staff = execute_allowed(
        engine, w.bob, new_run(engine, w.bob), "get_account_status", {"username": "alice"}
    )

    expected = {"username": "alice", "found": True, "locked": True, "groups": ["vpn-users"]}
    assert own.result == expected and staff.result == expected


def test_an_employee_cannot_read_someone_elses_account(engine, w):
    run = new_run(engine, w.alice)

    with pytest.raises(NotExecutable) as refused:
        execute_allowed(engine, w.alice, run, "get_account_status", {"username": "bob"})

    assert refused.value.decision.kind == "DENY"
    assert count(engine, "tool_invocations") == 0  # refused before anything was written


# --- what this path refuses to run ------------------------------------------------------------


@pytest.mark.parametrize(
    "tool, args",
    [
        ("unlock_account", {"username": "alice"}),
        ("request_group_access", {"sim_group": "vpn-users"}),
    ],
)
def test_a_tool_that_needs_approval_never_runs_here(engine, w, tool, args):
    run = new_run(engine, w.alice)

    with pytest.raises(NotExecutable) as refused:
        execute_allowed(engine, w.alice, run, tool, args)

    assert refused.value.decision.kind == "NEEDS_APPROVAL"
    assert count(engine, "tool_invocations") == 0
    assert rows(engine, "SELECT locked FROM sim_accounts WHERE username = 'alice'")[0][0] is True
    assert count(engine, "sim_group_memberships") == 0


def test_an_unknown_tool_and_a_deactivated_user_are_refused(engine, w):
    with pytest.raises(NotExecutable):
        execute_allowed(engine, w.alice, new_run(engine, w.alice), "format_disk", {})
    with pytest.raises(NotExecutable):  # erin is deactivated
        execute_allowed(
            engine, w.erin, new_run(engine, w.erin), "check_service_status", {"service": "vpn"}
        )

    assert count(engine, "tool_invocations") == 0


def test_a_run_that_belongs_to_someone_else_is_refused(engine, w):
    alices_run = new_run(engine, w.alice)

    with pytest.raises(UnknownRun):
        execute_allowed(engine, w.bob, alices_run, "check_service_status", {"service": "vpn"})

    assert count(engine, "tool_invocations") == 0


def test_a_run_carries_one_action_a_second_different_one_is_refused(engine, w):
    run = new_run(engine, w.alice)
    execute_allowed(engine, w.alice, run, "check_service_status", {"service": "vpn"})

    with pytest.raises(ActionConflict):
        execute_allowed(engine, w.alice, run, "create_ticket", TICKET)
    with pytest.raises(ActionConflict):  # same tool, different argument
        execute_allowed(engine, w.alice, run, "check_service_status", {"service": "wifi"})

    assert count(engine, "tickets") == 0
    assert [r.tool for r in rows(engine, "SELECT tool FROM tool_invocations")] == [
        "check_service_status"
    ]


# --- T1: tickets are audited, and idempotent --------------------------------------------------


def test_create_ticket_writes_the_ticket_and_one_audit_row(engine, w):
    run = new_run(engine, w.alice)

    out = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)

    assert (out.status, out.ran, out.result["created"]) == ("SUCCEEDED", True, True)
    ticket_id = out.result["ticket_id"]
    ticket = rows(engine, "SELECT * FROM tickets WHERE id = :id", id=ticket_id)[0]
    assert ticket.created_by == w.alice.id and ticket.source_run_id == run
    assert ticket.idempotency_key == invocation_key(run, "create_ticket", TICKET)
    assert audit(engine) == [("ticket_created", w.alice.id, str(ticket_id))]


def test_repeating_the_same_call_changes_nothing_and_returns_the_stored_result(engine, w):
    run = new_run(engine, w.alice)
    first = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)

    again = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)

    assert (again.status, again.ran, again.result) == ("SUCCEEDED", False, first.result)
    assert count(engine, "tickets") == 1
    assert count(engine, "audit_events") == 1
    assert count(engine, "tool_invocations") == 1


def test_eight_simultaneous_identical_calls_run_the_tool_exactly_once(engine, w):
    run = new_run(engine, w.alice)
    start = threading.Barrier(8)
    outcomes, errors = [], []

    def call():
        try:
            start.wait()
            outcomes.append(execute_allowed(engine, w.alice, run, "create_ticket", TICKET))
        except Exception as exc:  # collected so the test can fail with the real cause
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert [o.ran for o in outcomes].count(True) == 1  # one winner
    # A loser may arrive while the winner is still working, so it sees EXECUTING or the result.
    assert {o.status for o in outcomes} <= {"EXECUTING", "SUCCEEDED"}
    assert count(engine, "tickets") == 1 and count(engine, "audit_events") == 1
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "SUCCEEDED"


def test_update_ticket_adds_a_comment_and_audits_it(engine, w):
    first_run = new_run(engine, w.alice, "1")
    created = execute_allowed(engine, w.alice, first_run, "create_ticket", TICKET)
    ticket_id = created.result["ticket_id"]
    run = new_run(engine, w.alice, "2")
    args = {"ticket_id": ticket_id, "comment": "Still broken after a restart."}
    fresh = rows(engine, "SELECT created_at, updated_at FROM tickets")[0]
    assert fresh.updated_at == fresh.created_at  # a new ticket starts untouched

    out = execute_allowed(engine, w.alice, run, "update_ticket", args)
    again = execute_allowed(engine, w.alice, run, "update_ticket", args)

    comment = rows(engine, "SELECT * FROM ticket_comments")
    assert len(comment) == 1  # the repeat added nothing
    assert (comment[0].ticket_id, comment[0].author_id) == (ticket_id, w.alice.id)
    assert comment[0].body == "Still broken after a restart."
    assert out.result == {"ticket_id": ticket_id, "comment_id": comment[0].id}
    assert (again.ran, again.result) == (False, out.result)
    assert audit(engine)[-1] == ("ticket_commented", w.alice.id, str(ticket_id))
    assert [e for e, _, _ in audit(engine)].count("ticket_commented") == 1
    # "Was touched" is checked as "no longer equal to created_at", not "later than". The database
    # clock can step backwards (this happened on the WSL2 and Docker machine), and the test is
    # about whether the comment updated the ticket, not about the wall clock being monotonic.
    ticket = rows(engine, "SELECT created_at, updated_at FROM tickets")[0]
    assert ticket.updated_at != ticket.created_at


def test_helpdesk_may_comment_on_anyones_ticket_but_other_roles_may_not(engine, w):
    created = execute_allowed(engine, w.alice, new_run(engine, w.alice), "create_ticket", TICKET)
    args = {"ticket_id": created.result["ticket_id"], "comment": "Looking into it."}

    with pytest.raises(NotExecutable):  # carol is a security admin, not helpdesk staff
        execute_allowed(engine, w.carol, new_run(engine, w.carol), "update_ticket", args)
    assert count(engine, "ticket_comments") == 0

    execute_allowed(engine, w.bob, new_run(engine, w.bob), "update_ticket", args)
    assert rows(engine, "SELECT author_id FROM ticket_comments")[0][0] == w.bob.id


def test_a_ticket_that_does_not_exist_is_refused(engine, w):
    run = new_run(engine, w.alice)

    with pytest.raises(NotExecutable):
        execute_allowed(engine, w.alice, run, "update_ticket", {"ticket_id": 9999, "comment": "c"})

    assert count(engine, "tool_invocations") == 0


# --- failures and crashes ---------------------------------------------------------------------


def test_a_failing_tool_is_recorded_leaves_no_partial_change_and_is_not_retried(
    engine, w, monkeypatch
):
    calls = []

    def broken(conn, ctx, args):
        conn.execute(
            text(
                "INSERT INTO tickets (created_by, summary, description, category, idempotency_key) "
                "VALUES (:u, 's', 'd', 'other', 'partial-key-0001')"
            ),
            {"u": ctx.actor_id},
        )
        calls.append(1)
        raise RuntimeError("a secret the user typed")

    monkeypatch.setitem(executor.TOOLS, "create_ticket", broken)
    run = new_run(engine, w.alice)

    out = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)

    assert (out.status, out.ran, out.error, out.result) == ("FAILED", True, "RuntimeError", None)
    assert count(engine, "tickets") == 0  # the half-done insert was rolled back
    row = rows(engine, "SELECT status, error, result FROM tool_invocations")[0]
    assert (row.status, row.error, row.result) == ("FAILED", "RuntimeError", None)
    assert [e for e, _, _ in audit(engine)] == ["tool_failed"]
    detail = rows(engine, "SELECT detail::text FROM audit_events")[0][0]
    assert "secret" not in detail  # only the kind of error is recorded, never its text

    again = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)
    assert (again.status, again.ran, again.error) == ("FAILED", False, "RuntimeError")
    assert calls == [1]  # the tool did not run a second time


def test_a_ticket_cannot_exist_without_its_audit_row(engine, w, monkeypatch):
    def audit_is_down(*args, **kwargs):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr("app.db.tickets.record_audit", audit_is_down)

    out = execute_allowed(engine, w.alice, new_run(engine, w.alice), "create_ticket", TICKET)

    assert out.status == "FAILED"
    assert count(engine, "tickets") == 0  # the ticket went away with the failed audit write


def test_a_crash_after_executing_leaves_executing_and_nothing_runs_twice(engine, w, monkeypatch):
    calls = []

    def dies(conn, ctx, args):
        calls.append(1)
        raise SystemExit  # stands in for the process being killed: nothing after this runs

    monkeypatch.setitem(executor.TOOLS, "create_ticket", dies)
    run = new_run(engine, w.alice)

    with pytest.raises(SystemExit):
        execute_allowed(engine, w.alice, run, "create_ticket", TICKET)
    assert rows(engine, "SELECT status FROM tool_invocations")[0][0] == "EXECUTING"

    retry = execute_allowed(engine, w.alice, run, "create_ticket", TICKET)

    # Nothing re-runs it: a human or the recovery step decides what happens next.
    assert (retry.status, retry.ran) == ("EXECUTING", False)
    assert calls == [1] and count(engine, "tickets") == 0


# --- the table of runnable tools cannot drift from the registry -------------------------------


def test_the_executor_runs_exactly_the_t0_and_t1_tools_of_the_registry():
    assert set(executor.TOOLS) == {n for n, spec in REGISTRY.items() if spec.tier in (T0, T1)}