"""The action flow (BRIEF Flow B): plan, resolve, decide, then run / wait for a person / refuse.

The model only proposes. Everything after the plan is ordinary code:

    plan_action        one model call, no identity in it, never cached
    resolve_plan       "self" becomes the signed-in user; a name the user never typed is refused
    decision_for       decide(): ALLOW, NEEDS_APPROVAL(role) or DENY(reason)
        ALLOW           the executor runs the tool and the run finishes in the same commit
        NEEDS_APPROVAL  an approval request is stored, the run waits, NOTHING runs
        DENY            an audit row, a fixed reason, nothing stored but the run

A run carries at most one action. Every outcome is written to the run, so a replay of the same
request reads the stored result and never plans or runs anything again.

Returns the reply for the user, or None when the plan says no tool fits: the caller then answers
the question from the documents instead.
"""

from typing import Any

from sqlalchemy import Connection

from app.db.audit import record_audit
from app.db.runs import finish_run_in
from app.db.users import User
from app.llm.client import LLMResult
from app.llm.deadline import DeadlineLLM
from app.orchestrator.planner import plan_action
from app.orchestrator.runner import Pipeline, Trace, record_llm_calls
from app.policy import replies
from app.policy.approvals import request_approval
from app.policy.executor import LostClaim, decision_for, execute_allowed
from app.policy.plans import InvalidPlan, resolve_plan


def _usage(calls: list[LLMResult]) -> dict[str, Any]:
    if not calls:
        return {}
    return {
        "provider": calls[-1].provider,
        "model": calls[-1].model,
        "total_tokens": sum(c.tokens_in + c.tokens_out for c in calls),
    }


def _finish(
    conn: Connection, run_id: int, calls: list[LLMResult], status: str, outcome: str, reply: dict
) -> None:
    if not finish_run_in(
        conn, run_id, status=status, outcome=outcome, result=reply, **_usage(calls)
    ):
        raise LostClaim  # the run was no longer RUNNING: roll everything back


def _close(
    pipe: Pipeline, run_id: int, calls: list[LLMResult], status: str, outcome: str, reply: dict
) -> dict[str, Any]:
    with pipe.engine.begin() as conn:
        _finish(conn, run_id, calls, status, outcome, reply)
    return reply


def act_on_question(
    pipe: Pipeline, user: User, run, trace: Trace, deadline_at: float
) -> dict[str, Any] | None:
    llm = DeadlineLLM(pipe.llm, lambda: deadline_at - pipe.clock())  # never the answer cache
    planned = plan_action(llm, run.question)
    calls = planned.llm_calls
    record_llm_calls(trace, pipe, calls, "plan")

    if planned.outcome == "provider_unavailable":
        trace.step("plan", output_summary="provider_unavailable", error=planned.error)
        return _close(
            pipe, run.id, calls, "FAILED", "provider_unavailable", replies.unavailable_reply()
        )
    if planned.outcome == "invalid_plan":
        trace.step("plan", output_summary="invalid_plan", error=planned.error)
        return _close(pipe, run.id, calls, "ABSTAINED", "invalid_plan", replies.rephrase_reply())

    plan = planned.plan
    if plan.tool == "none":
        trace.step("plan", output_summary="none")
        return None  # nothing to do here: the caller answers from the documents

    try:
        resolved = resolve_plan(plan, user, run.question)
    except InvalidPlan as exc:  # the message names error kinds only, never what was written
        trace.step("plan", output_summary="rejected", error=str(exc))
        return _close(pipe, run.id, calls, "ABSTAINED", "plan_rejected", replies.rephrase_reply())
    # Only the tool name is traced: the arguments can hold the user's own words.
    trace.step("plan", output_summary=f"tool={resolved.tool}")

    decision = decision_for(pipe.engine, user, resolved.tool, resolved.args)
    trace.step("decision", output_summary=decision.kind)

    if decision.kind == "DENY":
        reply = replies.denied_reply(decision.reason)
        with pipe.engine.begin() as conn:  # the audit row and the finished run, in one commit
            record_audit(
                conn,
                actor_id=user.id,
                event_type="action_denied",
                object_type="run",
                object_id=run.id,
                detail={"run_id": run.id, "tool": resolved.tool, "reason": decision.reason},
            )
            _finish(conn, run.id, calls, "ABSTAINED", "action_denied", reply)
        return reply

    if decision.kind == "NEEDS_APPROVAL":
        approval = request_approval(
            pipe.engine, user, run.id, resolved.tool, resolved.args, ttl=pipe.approval_ttl
        )
        # The run now waits (AWAITING_APPROVAL). It is finished later, by the approver's decision.
        trace.step("approval", output_summary=f"id={approval.id} role={approval.required_role}")
        return replies.pending_reply()

    tool = resolved.tool

    def succeeded(conn: Connection, result: dict) -> None:
        reply = replies.done_reply(tool, result)
        _finish(conn, run.id, calls, "SUCCEEDED", "action_executed", reply)

    def failed(conn: Connection, error: str) -> None:
        _finish(conn, run.id, calls, "FAILED", "tool_failed", replies.failed_reply(tool))

    execution = execute_allowed(
        pipe.engine,
        user,
        run.id,
        tool,
        resolved.args,
        on_success=succeeded,
        on_failure=failed,
    )
    trace.step("tool", output_summary=f"{tool} {execution.status}", error=execution.error)
    if execution.status == "SUCCEEDED":
        return replies.done_reply(tool, execution.result)
    return replies.failed_reply(tool)