"""The action flow, one request at a time: intent, plan, decision, then run / wait / refuse.

These tests call handle_question directly, like the knowledge-flow tests call answer_question.
The POST /chat wiring comes in the next step. The model is always a FakeLLM with a script, and
a call with nothing left in the script raises, so "no model call" is checked by an empty script.
"""

import json
import uuid

import pytest
from sqlalchemy import text

from app.answer.generate import DEGRADED_BANNER
from app.db.runs import create_or_get_run, hash_request
from app.db.seed import seed_demo_users
from app.db.tickets import create_ticket
from app.db.users import get_user_by_email
from app.llm.fake import FakeLLM
from app.llm.fallback import AllProvidersFailed
from app.orchestrator.handle import handle_question
from app.orchestrator.intent import OUT_OF_SCOPE_MESSAGE
from app.orchestrator.runner import Pipeline
from app.policy import executor, replies
from app.policy.engine import NOT_ALLOWED, OWN_ACCOUNT_ONLY
from app.policy.sim import seed_sim
from app.retrieval.embedder import HashEmbedder

ACTION = json.dumps({"intent": "action"})
GOOD = json.dumps({"can_answer": True, "answer": "Restart the client [1].", "citations": [1]})


def plan(tool, **args):
    return json.dumps({"tool": tool, "args": args, "reason": "because"})


class FixedReranker:
    model_name = "fixed-test-reranker"

    def score(self, query, texts):
        return [5.0] * len(texts)


@pytest.fixture(autouse=True)
def demo_data(engine, clean_db):
    seed_demo_users(engine, "password-for-tests")
    seed_sim(engine)  # the simulated accounts and services the tools read


def pipeline(engine, llm, **extra):
    return Pipeline(
        engine=engine,
        embedder=HashEmbedder(),
        reranker=FixedReranker(),
        llm=llm,
        gate_threshold=-2.757,
        trust_classes={"fake": "local"},
        **extra,
    )


def ask(pipe, email, question):
    user = get_user_by_email(pipe.engine, email)
    run, _ = create_or_get_run(
        pipe.engine,
        user_id=user.id,
        idempotency_key=str(uuid.uuid4()),
        question=question,
        request_hash=hash_request({"question": question}),
    )
    return handle_question(pipe, user, run), run


def one(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).first()


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar()


def run_row(engine, run_id):
    return one(engine, "SELECT status, outcome, result FROM runs WHERE id = :id", id=run_id)


def steps(engine, run_id):
    with engine.connect() as conn:
        rows = conn.execute(
            text("SELECT step_type FROM run_steps WHERE run_id = :id ORDER BY seq"),
            {"id": run_id},
        ).all()
    return [r.step_type for r in rows]


def audit_events(engine):
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT event_type FROM audit_events ORDER BY id")).all()
    return [r.event_type for r in rows]


# --- the three outcomes of decide() -----------------------------------------------------------


def test_a_read_only_action_runs_at_once_and_is_recorded_without_an_audit_row(engine):
    llm = FakeLLM([ACTION, plan("check_service_status", service="email")])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Is the email service working?")

    assert reply["status"] == "done"
    assert reply["message"] == "email is degraded. Delayed delivery (simulated incident)"
    row = run_row(engine, run.id)
    assert (row.status, row.outcome, row.result) == ("SUCCEEDED", "action_executed", reply)
    invocation = one(
        engine, "SELECT tool, status FROM tool_invocations WHERE run_id = :r", r=run.id
    )
    assert (invocation.tool, invocation.status) == ("check_service_status", "SUCCEEDED")
    assert audit_events(engine) == []  # a read is recorded by the invocation row only
    assert steps(engine, run.id) == ["llm", "intent", "llm", "plan", "decision", "tool"]


def test_a_ticket_is_created_at_once_for_the_asker_and_audited(engine):
    llm = FakeLLM(
        [plan("create_ticket", summary="Laptop will not boot", description="Black screen")]
    )

    reply, run = ask(
        pipeline(engine, llm), "alice@demo.local", "Create a ticket: my laptop will not boot"
    )

    assert reply["status"] == "done" and reply["action"]["tool"] == "create_ticket"
    ticket = one(
        engine,
        "SELECT t.id, t.created_by, t.source_run_id, u.email FROM tickets t"
        " JOIN users u ON u.id = t.created_by",
    )
    assert (ticket.email, ticket.source_run_id) == ("alice@demo.local", run.id)
    assert reply["message"] == f"Ticket #{ticket.id} created."
    assert audit_events(engine) == ["ticket_created"]  # one audit row per write
    # The rule decided the intent, so the only model call is the planner's.
    assert steps(engine, run.id) == ["intent", "llm", "plan", "decision", "tool"]


def test_a_state_changing_request_waits_for_a_person_and_changes_nothing(engine):
    llm = FakeLLM([plan("unlock_account")])  # "self" is the default account

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Unlock my account")

    assert reply["status"] == "pending_approval"
    assert reply["action"] is None
    row = run_row(engine, run.id)
    assert (row.status, row.outcome, row.result) == ("AWAITING_APPROVAL", None, None)
    approval = one(
        engine, "SELECT status, tool, required_role, requested_by FROM approvals WHERE run_id = :r",
        r=run.id,
    )
    alice = get_user_by_email(engine, "alice@demo.local")
    assert (approval.status, approval.tool) == ("PENDING", "unlock_account")
    assert (approval.required_role, approval.requested_by) == ("helpdesk", alice.id)
    invocation = one(engine, "SELECT status FROM tool_invocations WHERE run_id = :r", r=run.id)
    assert invocation.status == "PROPOSED"  # the tool has NOT run
    assert one(engine, "SELECT locked FROM sim_accounts WHERE username = 'alice'").locked is True
    assert audit_events(engine) == ["approval_requested"]
    assert steps(engine, run.id) == ["intent", "llm", "plan", "decision", "approval"]


def test_an_employee_asking_for_someone_elses_account_is_refused_and_audited(engine):
    llm = FakeLLM([plan("unlock_account", username="bob")])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Unlock bob")

    assert reply == replies.denied_reply(OWN_ACCOUNT_ONLY)
    row = run_row(engine, run.id)
    assert (row.status, row.outcome, row.result) == ("ABSTAINED", "action_denied", reply)
    assert count(engine, "tool_invocations") == 0 and count(engine, "approvals") == 0
    assert audit_events(engine) == ["action_denied"]
    detail = one(engine, "SELECT detail FROM audit_events").detail
    assert detail == {"run_id": run.id, "tool": "unlock_account", "reason": OWN_ACCOUNT_ONLY}


def test_a_ticket_belonging_to_someone_else_cannot_be_commented_on_by_an_employee(engine):
    bob = get_user_by_email(engine, "bob@demo.local")
    ticket, _ = create_ticket(
        engine, created_by=bob.id, summary="Bob's", description="d", category="other",
        source_run_id=None, idempotency_key="bobs-ticket-0001",
    )
    llm = FakeLLM([plan("update_ticket", ticket_id=ticket.id, comment="hello")])

    question = f"Add a comment to ticket {ticket.id} saying hello"
    reply, run = ask(pipeline(engine, llm), "alice@demo.local", question)

    assert reply == replies.denied_reply(NOT_ALLOWED)
    assert count(engine, "ticket_comments") == 0
    assert run_row(engine, run.id).outcome == "action_denied"


def test_an_employee_can_comment_on_their_own_ticket(engine):
    alice = get_user_by_email(engine, "alice@demo.local")
    ticket, _ = create_ticket(
        engine, created_by=alice.id, summary="Mine", description="d", category="other",
        source_run_id=None, idempotency_key="alice-ticket-0001",
    )
    llm = FakeLLM([plan("update_ticket", ticket_id=ticket.id, comment="still broken")])

    reply, _ = ask(
        pipeline(engine, llm),
        "alice@demo.local",
        f"Add a comment to ticket {ticket.id} saying still broken",
    )

    assert reply["message"] == f"Added your comment to ticket #{ticket.id}."
    assert count(engine, "ticket_comments") == 1


# --- a proposal that cannot be used -----------------------------------------------------------


def test_a_plan_naming_an_account_the_question_never_mentioned_is_stopped(engine):
    llm = FakeLLM([plan("unlock_account", username="carol")])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Unlock my account")

    assert reply["status"] == "rephrase"
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("ABSTAINED", "plan_rejected")
    assert count(engine, "tool_invocations") == 0 and count(engine, "approvals") == 0


def test_an_unusable_plan_after_one_repair_asks_the_user_to_rephrase(engine):
    llm = FakeLLM(["not json", "still not json"])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Create a ticket: broken monitor")

    assert reply["status"] == "rephrase"
    assert len(llm.calls) == 2
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("ABSTAINED", "invalid_plan")
    assert count(engine, "tool_invocations") == 0


def test_a_provider_outage_while_planning_fails_the_run_and_changes_nothing(engine):
    llm = FakeLLM([AllProvidersFailed(["groq: timeout"])])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Create a ticket: broken monitor")

    assert reply["status"] == "unavailable"
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("FAILED", "provider_unavailable")
    assert count(engine, "tickets") == 0 and count(engine, "tool_invocations") == 0


def test_a_tool_that_raises_fails_the_run_with_no_trace_of_what_the_user_typed(
    engine, monkeypatch
):
    def boom(conn, ctx, args):
        raise RuntimeError("secret question text")

    monkeypatch.setitem(executor.TOOLS, "create_ticket", boom)
    llm = FakeLLM([plan("create_ticket", summary="s", description="d")])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "Create a ticket: s")

    assert reply["status"] == "failed"
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("FAILED", "tool_failed")
    assert "secret" not in json.dumps(row.result)
    invocation = one(
        engine, "SELECT status, error FROM tool_invocations WHERE run_id = :r", r=run.id
    )
    assert (invocation.status, invocation.error) == ("FAILED", "RuntimeError")
    assert audit_events(engine) == ["tool_failed"]
    assert count(engine, "tickets") == 0


# --- the other routes -------------------------------------------------------------------------


def test_when_no_tool_fits_the_question_is_answered_from_the_documents(engine, add_document):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    none = json.dumps({"tool": "none", "args": {}})
    llm = FakeLLM([ACTION, none, GOOD])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "my vpn client keeps dropping")

    assert reply["status"] == "answered" and reply["message"] == "Restart the client [1]."
    row = run_row(engine, run.id)
    assert (row.status, row.outcome) == ("SUCCEEDED", "answered")
    # One continuous trace across both flows. The UNIQUE (run_id, seq) index would reject a clash.
    assert steps(engine, run.id) == [
        "llm", "intent", "llm", "plan", "retrieve", "gate", "llm",
    ]
    assert count(engine, "tool_invocations") == 0


def test_small_talk_gets_the_fixed_reply_without_any_model_call(engine):
    llm = FakeLLM([])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "hello")

    assert reply == {
        "status": "out_of_scope",
        "message": OUT_OF_SCOPE_MESSAGE,
        "citations": [],
        "ticket_offer": False,
    }
    row = run_row(engine, run.id)
    assert (row.status, row.outcome, row.result) == ("ABSTAINED", "out_of_scope", reply)


def test_a_broken_router_sends_the_question_to_the_knowledge_flow(engine, add_document):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    llm = FakeLLM([AllProvidersFailed(["groq: timeout"]), GOOD])

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "my vpn client keeps dropping")

    assert reply["status"] == "answered"
    assert steps(engine, run.id) == ["intent", "retrieve", "gate", "llm"]


def test_all_providers_down_for_both_calls_still_ends_in_the_degraded_answer(engine, add_document):
    add_document("vpn.md", "VPN guide", "internal", "Restart the vpn client and check the gateway.")
    down = AllProvidersFailed(["groq: timeout"])
    llm = FakeLLM([down, down])  # the router, then the answer

    reply, run = ask(pipeline(engine, llm), "alice@demo.local", "my vpn client keeps dropping")

    assert reply["status"] == "degraded" and reply["message"] == DEGRADED_BANNER
    assert run_row(engine, run.id).status == "SUCCEEDED"


# --- what the model is told -------------------------------------------------------------------


def test_the_planner_and_router_get_no_identity_and_never_the_answer_cache(engine):
    llm = FakeLLM([ACTION, plan("unlock_account")])
    scopes = []

    def answer_client(scope):  # only the knowledge flow may ask for the cached client
        scopes.append(scope)
        return llm

    pipe = pipeline(engine, llm, llm_for_answers=answer_client)
    ask(pipe, "alice@demo.local", "I am locked out, please sort it out")

    assert len(llm.calls) == 2
    sent = json.dumps([call["messages"] for call in llm.calls])
    for forbidden in ("alice", "demo.local", "employee", "helpdesk", "everyone"):
        assert forbidden not in sent
    assert scopes == []