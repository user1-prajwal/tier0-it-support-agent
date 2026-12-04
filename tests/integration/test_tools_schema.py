"""The database guards behind tool invocations and approvals (BRIEF sections 7 and 8).

The application checks each safety rule first and gives a clear error. The schema enforces the
same rules again, so a bug in Python cannot break them. Each test below tries to break one rule
directly in SQL and expects the database itself to refuse.

Every test runs inside a transaction that is rolled back at the end.
"""

import json
import re
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.demo_users import DEMO_USERS
from app.db.runs import create_or_get_run
from app.db.seed import seed_demo_users
from app.db.users import get_user_by_email
from app.policy.sim import SIM_ACCOUNTS, SIM_SERVICES, seed_sim
from app.policy.tools import REGISTRY, SIM_GROUPS, T2

HASH, KEY = "a" * 64, "1" * 64
ALL_STATUSES = (
    "PROPOSED",
    "APPROVED",
    "EXECUTING",
    "SUCCEEDED",
    "FAILED",
    "UNCERTAIN",
    "REJECTED",
    "EXPIRED",
)
# How an invocation legitimately arrives at each final state.
PATH_TO = {
    "REJECTED": ["REJECTED"],
    "EXPIRED": ["EXPIRED"],
    "SUCCEEDED": ["EXECUTING", "SUCCEEDED"],
    "FAILED": ["EXECUTING", "FAILED"],
    "UNCERTAIN": ["EXECUTING", "UNCERTAIN"],
}


@pytest.fixture
def world(engine, clean_db):
    """The demo users, plus one run asked by alice (committed, so every test can use it)."""
    seed_demo_users(engine, "password-for-tests")
    ids = {n: get_user_by_email(engine, f"{n}@demo.local").id for n in ("alice", "bob", "carol")}
    run, _ = create_or_get_run(
        engine,
        user_id=ids["alice"],
        idempotency_key="schema-test-0001",
        question="unlock my account",
        request_hash="h",
    )
    return SimpleNamespace(run_id=run.id, **ids)


@pytest.fixture
def conn(engine, world):
    with engine.connect() as connection:
        outer = connection.begin()
        yield connection
        outer.rollback()  # leave nothing behind


def assert_refused(conn, sql, params=None, *, because):
    """The database must refuse this statement, and say why."""
    with pytest.raises(DBAPIError) as raised, conn.begin_nested():
        conn.execute(text(sql), params or {})
    assert because in str(raised.value)


def propose(conn, w, tool="unlock_account", run_id=None, key=KEY):
    return conn.execute(
        text(
            "INSERT INTO tool_invocations (run_id, tool, args, args_hash, idempotency_key) "
            "VALUES (:run_id, :tool, CAST(:args AS jsonb), :h, :k) RETURNING id"
        ),
        {
            "run_id": run_id or w.run_id,
            "tool": tool,
            "args": json.dumps({"username": "alice"}),
            "h": HASH,
            "k": key,
        },
    ).scalar_one()


def new_run(conn, w, tag):
    return conn.execute(
        text(
            "INSERT INTO runs (user_id, question, idempotency_key, request_hash) "
            "VALUES (:u, 'q', :k, 'h') RETURNING id"
        ),
        {"u": w.alice, "k": f"run-key-{tag}-0001"},
    ).scalar_one()


def set_status(conn, invocation_id, status):
    conn.execute(
        text("UPDATE tool_invocations SET status = :s WHERE id = :id"),
        {"s": status, "id": invocation_id},
    )


def ask(
    conn,
    w,
    invocation_id,
    *,
    requested_by=None,
    args_hash=HASH,
    role="helpdesk",
    tool="unlock_account",
    expires="now() + interval '1 day'",
):
    """Insert a pending approval. `expires` is a fixed SQL fragment written in this file."""
    return conn.execute(
        text(
            "INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, "
            "required_role, expires_at) "
            f"VALUES (:run_id, :inv, :by, :tool, :h, :role, {expires}) RETURNING id"
        ),
        {
            "run_id": w.run_id,
            "inv": invocation_id,
            "by": requested_by or w.alice,
            "tool": tool,
            "h": args_hash,
            "role": role,
        },
    ).scalar_one()


DECIDE = (
    "UPDATE approvals SET status = :s, decided_by = :who, decided_at = now(), "
    "decision_note = :note WHERE id = :id"
)


def decide(conn, approval_id, status, who, note=None):
    conn.execute(text(DECIDE), {"s": status, "who": who, "note": note, "id": approval_id})


# --- tool_invocations ---------------------------------------------------------------------------


def test_an_invocation_walks_the_allowed_path_to_success(conn, world):
    inv = propose(conn, world)

    for status in ("APPROVED", "EXECUTING", "SUCCEEDED"):
        set_status(conn, inv, status)

    got = conn.execute(text("SELECT status FROM tool_invocations WHERE id = :i"), {"i": inv})
    assert got.scalar_one() == "SUCCEEDED"


def test_an_allowed_tool_may_go_straight_from_proposed_to_executing(conn, world):
    inv = propose(conn, world, tool="create_ticket")

    set_status(conn, inv, "EXECUTING")  # no approval step for T0 and T1 (policy said ALLOW)


@pytest.mark.parametrize("final", PATH_TO)
def test_a_final_invocation_state_can_never_be_left(conn, world, final):
    inv = propose(conn, world)
    for status in PATH_TO[final]:
        set_status(conn, inv, status)

    for target in ALL_STATUSES:  # including its own state: a final row is not even editable
        assert_refused(
            conn,
            "UPDATE tool_invocations SET status = :s WHERE id = :id",
            {"s": target, "id": inv},
            because="is not allowed",
        )


def test_a_rejected_or_expired_invocation_can_never_execute(conn, world):
    # The line the brief cares most about, spelled out on its own.
    for final in ("REJECTED", "EXPIRED"):
        inv = propose(conn, world, run_id=new_run(conn, world, final), key=final[0] * 64)
        set_status(conn, inv, final)
        assert_refused(
            conn,
            "UPDATE tool_invocations SET status = 'EXECUTING' WHERE id = :id",
            {"id": inv},
            because="is not allowed",
        )


def test_an_invocation_cannot_skip_the_executing_step(conn, world):
    inv = propose(conn, world)

    assert_refused(
        conn,
        "UPDATE tool_invocations SET status = 'SUCCEEDED' WHERE id = :id",
        {"id": inv},
        because="is not allowed",
    )


@pytest.mark.parametrize(
    ("assignment", "value"),
    [
        ("args = CAST(:v AS jsonb)", json.dumps({"username": "bob"})),
        ("tool = :v", "request_group_access"),
        ("args_hash = :v", "b" * 64),
        ("idempotency_key = :v", "2" * 64),
    ],
    ids=["args", "tool", "args_hash", "idempotency_key"],
)
def test_what_was_proposed_cannot_be_edited_afterwards(conn, world, assignment, value):
    inv = propose(conn, world)

    assert_refused(
        conn,
        f"UPDATE tool_invocations SET {assignment} WHERE id = :id",
        {"v": value, "id": inv},
        because="immutable",
    )


def test_a_run_carries_at_most_one_action(conn, world):
    propose(conn, world)

    assert_refused(
        conn,
        "INSERT INTO tool_invocations (run_id, tool, args, args_hash, idempotency_key) "
        "VALUES (:r, 'create_ticket', '{}', :h, :k)",
        {"r": world.run_id, "h": HASH, "k": "2" * 64},
        because="duplicate key",
    )


def test_the_invocation_idempotency_key_is_unique(conn, world):
    propose(conn, world)
    other_run = new_run(conn, world, "second")

    assert_refused(
        conn,
        "INSERT INTO tool_invocations (run_id, tool, args, args_hash, idempotency_key) "
        "VALUES (:r, 'create_ticket', '{}', :h, :k)",
        {"r": other_run, "h": HASH, "k": KEY},
        because="duplicate key",
    )


def test_an_unknown_tool_cannot_be_stored(conn, world):
    assert_refused(
        conn,
        "INSERT INTO tool_invocations (run_id, tool, args, args_hash, idempotency_key) "
        "VALUES (:r, 'format_disk', '{}', :h, :k)",
        {"r": world.run_id, "h": HASH, "k": KEY},
        because="violates check constraint",
    )


# --- approvals ----------------------------------------------------------------------------------


def test_a_different_user_can_approve_and_the_decision_is_recorded(conn, world):
    inv = propose(conn, world)
    approval = ask(conn, world, inv)

    decide(conn, approval, "APPROVED", world.bob, note="ok")

    row = conn.execute(
        text("SELECT status, decided_by, decided_at IS NOT NULL FROM approvals WHERE id = :i"),
        {"i": approval},
    ).one()
    assert tuple(row) == ("APPROVED", world.bob, True)


def test_an_expiry_is_decided_by_nobody(conn, world):
    approval = ask(conn, world, propose(conn, world))

    decide(conn, approval, "EXPIRED", None)


def test_the_requester_cannot_approve_their_own_request(conn, world):
    approval = ask(conn, world, propose(conn, world))

    assert_refused(
        conn,
        DECIDE,
        {"s": "APPROVED", "who": world.alice, "note": None, "id": approval},
        because="approvals_no_self_decision",
    )


def test_requested_by_must_be_the_owner_of_the_run(conn, world):
    inv = propose(conn, world)

    # Claiming bob asked, so that bob "approving" would not look like self-approval.
    assert_refused(
        conn,
        "INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, "
        "required_role, expires_at) "
        "VALUES (:r, :i, :by, 'unlock_account', :h, 'helpdesk', now() + interval '1 day')",
        {"r": world.run_id, "i": inv, "by": world.bob, "h": HASH},
        because="approvals_requester_fk",
    )


def test_an_approval_cannot_point_at_different_arguments(conn, world):
    inv = propose(conn, world)

    assert_refused(
        conn,
        "INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, "
        "required_role, expires_at) "
        "VALUES (:r, :i, :by, 'unlock_account', :h, 'helpdesk', now() + interval '1 day')",
        {"r": world.run_id, "i": inv, "by": world.alice, "h": "b" * 64},
        because="approvals_invocation_fk",
    )


def test_only_state_changing_tools_can_need_an_approval(conn, world):
    inv = propose(conn, world, tool="create_ticket")

    assert_refused(
        conn,
        "INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, "
        "required_role, expires_at) "
        "VALUES (:r, :i, :by, 'create_ticket', :h, 'helpdesk', now() + interval '1 day')",
        {"r": world.run_id, "i": inv, "by": world.alice, "h": HASH},
        because="approvals_tool_check",
    )


def test_one_invocation_has_one_approval(conn, world):
    inv = propose(conn, world)
    ask(conn, world, inv)

    assert_refused(
        conn,
        "INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, "
        "required_role, expires_at) "
        "VALUES (:r, :i, :by, 'unlock_account', :h, 'helpdesk', now() + interval '1 day')",
        {"r": world.run_id, "i": inv, "by": world.alice, "h": HASH},
        because="duplicate key",
    )


def test_an_approval_cannot_expire_before_it_was_created(conn, world):
    inv = propose(conn, world)

    with pytest.raises(DBAPIError) as raised, conn.begin_nested():
        ask(conn, world, inv, expires="now() - interval '1 hour'")
    assert "approvals_expiry_after_creation" in str(raised.value)


def test_approving_needs_a_decider(conn, world):
    approval = ask(conn, world, propose(conn, world))

    assert_refused(
        conn,
        "UPDATE approvals SET status = 'APPROVED', decided_at = now() WHERE id = :id",
        {"id": approval},
        because="approvals_decider_matches_status",
    )


def test_a_decision_note_is_capped_at_500_characters(conn, world):
    approval = ask(conn, world, propose(conn, world))

    assert_refused(
        conn,
        DECIDE,
        {"s": "APPROVED", "who": world.bob, "note": "x" * 501, "id": approval},
        because="violates check constraint",
    )


@pytest.mark.parametrize("later", ["REJECTED", "PENDING", "EXPIRED"])
def test_a_decided_approval_can_never_change(conn, world, later):
    approval = ask(conn, world, propose(conn, world))
    decide(conn, approval, "APPROVED", world.bob)

    assert_refused(
        conn,
        "UPDATE approvals SET status = :s WHERE id = :id",
        {"s": later, "id": approval},
        because="is not allowed",
    )


def test_a_pending_approval_cannot_be_given_more_time(conn, world):
    approval = ask(conn, world, propose(conn, world))

    assert_refused(
        conn,
        "UPDATE approvals SET expires_at = expires_at + interval '1 day' WHERE id = :id",
        {"id": approval},
        because="is not allowed",
    )


# --- ticket_comments ----------------------------------------------------------------------------


def make_ticket(conn, w):
    return conn.execute(
        text(
            "INSERT INTO tickets (created_by, summary, description, category, idempotency_key) "
            "VALUES (:u, 's', 'd', 'other', 'ticket-key-0001') RETURNING id"
        ),
        {"u": w.alice},
    ).scalar_one()


COMMENT = (
    "INSERT INTO ticket_comments (ticket_id, author_id, body, idempotency_key) "
    "VALUES (:t, :a, :b, :k)"
)


def test_a_comment_is_unique_per_author_and_key(conn, world):
    ticket = make_ticket(conn, world)
    row = {"t": ticket, "a": world.alice, "b": "hello", "k": "comment-key-0001"}
    conn.execute(text(COMMENT), row)

    assert_refused(conn, COMMENT, row, because="duplicate key")


@pytest.mark.parametrize(
    ("body", "key"),
    [("   ", "comment-key-0001"), ("x" * 2001, "comment-key-0001"), ("fine", "short")],
    ids=["blank body", "body too long", "key too short"],
)
def test_a_bad_comment_is_refused(conn, world, body, key):
    ticket = make_ticket(conn, world)

    assert_refused(
        conn,
        COMMENT,
        {"t": ticket, "a": world.alice, "b": body, "k": key},
        because="violates check constraint",
    )


def test_a_comment_needs_a_real_ticket(conn, world):
    assert_refused(
        conn,
        COMMENT,
        {"t": 999999, "a": world.alice, "b": "hello", "k": "comment-key-0001"},
        because="violates foreign key",
    )


# --- the simulated systems ----------------------------------------------------------------------


def test_a_membership_needs_a_listed_group_and_a_known_account(conn, world):
    conn.execute(text("INSERT INTO sim_accounts (username) VALUES ('alice')"))
    insert = "INSERT INTO sim_group_memberships (username, sim_group) VALUES (:u, :g)"

    conn.execute(text(insert), {"u": "alice", "g": "vpn-users"})  # fine
    assert_refused(conn, insert, {"u": "alice", "g": "domain-root"}, because="violates check")
    assert_refused(conn, insert, {"u": "ghost", "g": "vpn-users"}, because="violates foreign key")
    assert_refused(conn, insert, {"u": "alice", "g": "vpn-users"}, because="duplicate key")


def test_simulated_names_are_lowercase_and_statuses_are_listed(conn, world):
    assert_refused(
        conn, "INSERT INTO sim_accounts (username) VALUES ('Alice')", because="violates check"
    )
    assert_refused(
        conn,
        "INSERT INTO sim_services (name, status) VALUES ('vpn', 'on-fire')",
        because="violates check",
    )


def test_no_simulated_table_is_linked_to_the_access_system(conn):
    # Granting a simulated group must never be able to change what anyone may read in Tier0.
    outward = conn.execute(
        text(
            "SELECT c.conrelid::regclass::text, c.confrelid::regclass::text FROM pg_constraint c "
            "WHERE c.contype = 'f' AND c.conrelid::regclass::text LIKE 'sim\\_%' "
            "AND c.confrelid::regclass::text <> 'sim_accounts'"
        )
    ).all()
    inward = conn.execute(
        text(
            "SELECT c.conrelid::regclass::text FROM pg_constraint c WHERE c.contype = 'f' "
            "AND c.confrelid::regclass::text LIKE 'sim\\_%' "
            "AND c.conrelid::regclass::text NOT LIKE 'sim\\_%'"
        )
    ).all()
    assert outward == [] and inward == []


def test_every_simulated_table_says_so_in_its_comment(conn):
    rows = conn.execute(
        text(
            "SELECT relname, obj_description(oid, 'pg_class') FROM pg_class "
            "WHERE relkind = 'r' AND relname LIKE 'sim\\_%'"
        )
    ).all()
    assert {name for name, _ in rows} == {
        "sim_accounts",
        "sim_services",
        "sim_group_memberships",
    }
    assert all((comment or "").startswith("SIMULATED") for _, comment in rows)


# --- the database lists cannot drift from the code that uses them -------------------------------


def literals(conn, constraint):
    definition = conn.execute(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
        {"n": constraint},
    ).scalar_one()
    return set(re.findall(r"'([^']+)'", definition))


def test_the_tool_lists_in_the_database_match_the_registry(conn):
    t2 = {name for name, spec in REGISTRY.items() if spec.tier == T2}
    approvers = {spec.approver_role for spec in REGISTRY.values() if spec.tier == T2}

    assert literals(conn, "tool_invocations_tool_check") == set(REGISTRY)
    assert literals(conn, "approvals_tool_check") == t2
    assert approvers <= literals(conn, "approvals_required_role_check")
    assert literals(conn, "sim_group_memberships_sim_group_check") == set(SIM_GROUPS)


# --- seeding the simulated directory ------------------------------------------------------------


def test_seed_sim_adds_the_demo_directory_once_and_never_changes_existing_rows(engine, clean_db):
    assert seed_sim(engine) == (len(SIM_ACCOUNTS), len(SIM_SERVICES))
    assert seed_sim(engine) == (0, 0)

    with engine.begin() as conn:
        locked = "SELECT locked FROM sim_accounts WHERE username = 'alice'"
        assert conn.execute(text(locked)).scalar_one() is True  # the demo unlocks her
        conn.execute(text("UPDATE sim_accounts SET locked = false WHERE username = 'alice'"))

    assert seed_sim(engine) == (0, 0)
    with engine.connect() as conn:
        assert conn.execute(text(locked)).scalar_one() is False  # not re-locked by the seed


def test_the_simulated_accounts_are_the_demo_users(engine):
    names = {email.split("@")[0] for email in (u.email for u in DEMO_USERS)}

    assert {name for name, _ in SIM_ACCOUNTS} == names