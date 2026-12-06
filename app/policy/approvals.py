"""Human approval for state-changing tools (BRIEF section 8, T2).

  request_approval  creates the invocation (PROPOSED) and a PENDING approval, and moves the run
                    to AWAITING_APPROVAL. Nothing runs.
  decide_approval   an approver says approve or reject. Approving runs the tool once. Rejecting,
                    or deciding too late, closes the request and runs nothing.

The decision-time checks, in order:
  1. the approver holds the role the registry asked for (otherwise: not found, so nobody can
     probe which approval ids exist);
  2. the approver is not the requester;
  3. the approval is still PENDING and not expired;
  4. the arguments about to run hash to the value stored when the approval was requested;
  5. the decision is written to audit_events, in the same transaction as the decision.

The decision itself is ONE compare-and-set: UPDATE approvals ... WHERE status = 'PENDING' AND
expires_at > now(). Of two decisions racing, exactly one matches a row. The other looks again
and either returns the stored result (the same decision by the same person) or is refused.

Approving also moves the invocation to EXECUTING in the same transaction, so there is no
resting state between "approved" and "running" that a crash could leave behind. The tool then
runs through the same transactions as the T0/T1 path (executor.perform), and the run is
finished in the same commit as the result.
"""

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, Engine, text

from app.db.audit import record_audit
from app.policy import replies
from app.policy.engine import Actor, Decision, decide
from app.policy.executor import (
    APPROVED_TOOLS,
    ExecutorError,
    LostClaim,
    ToolContext,
    perform,
    propose_invocation,
)
from app.policy.keys import args_hash, invocation_key
from app.policy.plans import stored_args

APPROVE, REJECT = "approve", "reject"

log = logging.getLogger(__name__)


class ApprovalError(Exception):
    """Base class. Messages are fixed text: they never repeat what anyone typed."""


class NotApprovable(ApprovalError):
    """decide() did not say NEEDS_APPROVAL, so there is nothing to ask a human about."""

    def __init__(self, decision: Decision):
        super().__init__("this action does not go through an approval")
        self.decision = decision


class ApprovalNotFound(ApprovalError):
    """No such approval, or the person may not decide it. The two look the same on purpose."""

    def __init__(self):
        super().__init__("no such approval")


class SelfApproval(ApprovalError):
    def __init__(self):
        super().__init__("you cannot decide your own request")


class ArgumentsChanged(ApprovalError):
    def __init__(self):
        super().__init__("the arguments differ from the ones that were approved")


class AlreadyDecided(ApprovalError):
    """The approval was decided by someone else, or has expired. reason: already_decided|expired."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Approval:
    id: int
    run_id: int
    invocation_id: int
    requested_by: int
    tool: str
    required_role: str
    status: str
    expires_at: datetime
    created: bool  # False when this request had already been made (a replay)


@dataclass(frozen=True)
class Decided:
    approval_status: str  # APPROVED or REJECTED
    invocation_status: str  # for example SUCCEEDED, FAILED, EXECUTING (if still running), REJECTED
    result: dict[str, Any] | None
    error: str | None
    ran: bool  # True only for the one caller that actually ran the tool


# --- statements -------------------------------------------------------------------------------

_INSERT_APPROVAL = text(
    """
    INSERT INTO approvals (run_id, invocation_id, requested_by, tool, args_hash, required_role,
                           expires_at)
    VALUES (:run_id, :invocation_id, :requested_by, :tool, :args_hash, :required_role,
            now() + make_interval(secs => :ttl_seconds))
    ON CONFLICT (invocation_id) DO NOTHING
    RETURNING id
    """
)
_APPROVAL_OF = text(
    """
    SELECT id, run_id, invocation_id, requested_by, tool, required_role, status, expires_at
    FROM approvals WHERE invocation_id = :invocation_id
    """
)
_RUN_AWAIT = text(
    "UPDATE runs SET status = 'AWAITING_APPROVAL' "
    "WHERE id = :id AND status = 'RUNNING' RETURNING id"
)
_LOAD = text(
    """
    SELECT a.id, a.run_id, a.invocation_id, a.requested_by, a.tool, a.args_hash,
           a.required_role, a.status, a.decided_by, (a.expires_at <= now()) AS expired,
           i.args, i.idempotency_key, i.status AS invocation_status, i.result, i.error
    FROM approvals a
    JOIN tool_invocations i ON i.id = a.invocation_id
    WHERE a.id = :id
    """
)
# The decision. One statement, so of two racing decisions exactly one matches a row.
_DECIDE = text(
    """
    UPDATE approvals
    SET status = :status, decided_by = :decided_by, decided_at = now(), decision_note = :note
    WHERE id = :id AND status = 'PENDING' AND expires_at > now()
    RETURNING id
    """
)
_EXPIRE = text(
    """
    UPDATE approvals SET status = 'EXPIRED', decided_at = now()
    WHERE id = :id AND status = 'PENDING' AND expires_at <= now()
    RETURNING id
    """
)
_OVERDUE = text(
    """
    SELECT id, run_id, invocation_id, tool FROM approvals
    WHERE status = 'PENDING' AND expires_at <= now()
    ORDER BY expires_at, id
    LIMIT :batch
    """
)
_INVOCATION_APPROVE = text(
    "UPDATE tool_invocations SET status = 'APPROVED' WHERE id = :id AND status = 'PROPOSED' "
    "RETURNING id"
)
_INVOCATION_EXECUTING = text(
    """
    UPDATE tool_invocations SET status = 'EXECUTING', started_at = now()
    WHERE id = :id AND status = 'APPROVED'
    RETURNING id
    """
)
_INVOCATION_CLOSE = text(
    """
    UPDATE tool_invocations SET status = :status, finished_at = now()
    WHERE id = :id AND status = 'PROPOSED'
    RETURNING id
    """
)
_RUN_FINISH = text(
    """
    UPDATE runs
    SET status = :status, outcome = :outcome, result = CAST(:result AS jsonb), finished_at = now()
    WHERE id = :id AND status = 'AWAITING_APPROVAL'
    RETURNING id
    """
)


def _must_match(conn: Connection, statement, params: dict) -> None:
    """Run a compare-and-set that must match one row. Zero rows means the state is not what the
    approval says it is: stop, and let the caller's transaction roll back."""
    if conn.execute(statement, params).first() is None:
        raise LostClaim


def _finish_run(conn: Connection, run_id: int, status: str, outcome: str, result: dict) -> None:
    params = {"id": run_id, "status": status, "outcome": outcome, "result": json.dumps(result)}
    _must_match(conn, _RUN_FINISH, params)


# --- asking -----------------------------------------------------------------------------------


def request_approval(
    engine: Engine,
    user: Actor,
    run_id: int,
    tool: str,
    args: dict[str, Any],
    *,
    ttl: timedelta,
    request_id: str | None = None,
) -> Approval:
    """Record that `user` wants a T2 tool run, and wait for a human. Idempotent per run.

    Raises NotApprovable (decide() did not say NEEDS_APPROVAL), UnknownRun and ActionConflict.
    """
    decision = decide(user, tool, args)
    if decision.kind != "NEEDS_APPROVAL":
        raise NotApprovable(decision)

    stored = stored_args(tool, args, user)
    key = invocation_key(run_id, tool, stored)
    with engine.begin() as conn:
        invocation = propose_invocation(conn, user.id, run_id, tool, stored, key)
        inserted = conn.execute(
            _INSERT_APPROVAL,
            {
                "run_id": run_id,
                "invocation_id": invocation.id,
                "requested_by": user.id,
                "tool": tool,
                "args_hash": args_hash(stored),
                "required_role": decision.required_role,
                "ttl_seconds": ttl.total_seconds(),
            },
        ).first()
        if inserted is not None:
            _must_match(conn, _RUN_AWAIT, {"id": run_id})  # the run must have been RUNNING
            record_audit(
                conn,
                actor_id=user.id,
                event_type="approval_requested",
                object_type="approval",
                object_id=inserted.id,
                detail={"run_id": run_id, "tool": tool, "required_role": decision.required_role},
                request_id=request_id,
            )
        row = conn.execute(_APPROVAL_OF, {"invocation_id": invocation.id}).one()
    return Approval(*row, created=inserted is not None)


# --- deciding ---------------------------------------------------------------------------------


def _refuse(engine: Engine, approver: Actor, row, reason: str, request_id: str | None) -> None:
    """Write down a refused decision. Its own transaction: the caller is about to raise."""
    with engine.begin() as conn:
        record_audit(
            conn,
            actor_id=approver.id,
            event_type="approval_refused",
            object_type="approval",
            object_id=row.id,
            detail={"reason": reason, "run_id": row.run_id},
            request_id=request_id,
        )


def _close(
    conn: Connection,
    row,
    *,
    invocation_status: str,
    outcome: str,
    reply: dict[str, Any],
    actor_id: int | None,
    request_id: str | None,
) -> None:
    """The rest of a rejection or an expiry, in the caller's transaction: the invocation is
    closed, the run FAILED with its outcome and the reply its requester will read, and an audit
    row written. Nothing is executed."""
    _must_match(conn, _INVOCATION_CLOSE, {"id": row.invocation_id, "status": invocation_status})
    _finish_run(conn, row.run_id, "FAILED", outcome, reply)
    record_audit(
        conn,
        actor_id=actor_id,  # None: the system acted (an expiry)
        event_type=outcome,
        object_type="approval",
        object_id=row.id,
        detail={"run_id": row.run_id, "tool": row.tool},
        request_id=request_id,
    )


def _expire(engine: Engine, row, request_id: str | None) -> bool:
    """Close an overdue approval as EXPIRED. True if this call did it, False if someone else
    (the sweep, another late decision) already had."""
    with engine.begin() as conn:
        if conn.execute(_EXPIRE, {"id": row.id}).first() is None:
            return False
        _close(
            conn,
            row,
            invocation_status="EXPIRED",
            outcome="approval_expired",
            reply=replies.expired_reply(),
            actor_id=None,
            request_id=request_id,
        )
    return True


def _reject(engine: Engine, approver: Actor, row, note: str | None, request_id: str | None):
    params = {"id": row.id, "status": "REJECTED", "decided_by": approver.id, "note": note}
    with engine.begin() as conn:
        if conn.execute(_DECIDE, params).first() is None:
            return None  # lost the race, or it expired a moment ago
        _close(
            conn,
            row,
            invocation_status="REJECTED",
            outcome="approval_rejected",
            reply=replies.rejected_reply(),
            actor_id=approver.id,
            request_id=request_id,
        )
    return Decided("REJECTED", "REJECTED", None, None, ran=False)


def _approve(engine: Engine, approver: Actor, row, note: str | None, request_id: str | None):
    params = {"id": row.id, "status": "APPROVED", "decided_by": approver.id, "note": note}
    with engine.begin() as conn:  # the decision, and the claim to execute, in one commit
        if conn.execute(_DECIDE, params).first() is None:
            return None  # lost the race, or it expired a moment ago
        _must_match(conn, _INVOCATION_APPROVE, {"id": row.invocation_id})
        _must_match(conn, _INVOCATION_EXECUTING, {"id": row.invocation_id})
        record_audit(
            conn,
            actor_id=approver.id,
            event_type="approval_approved",
            object_type="approval",
            object_id=row.id,
            detail={"run_id": row.run_id, "tool": row.tool},
            request_id=request_id,
        )

    tool = row.tool

    def run_succeeded(conn: Connection, result: dict) -> None:
        reply = replies.done_reply(tool, result)
        _finish_run(conn, row.run_id, "SUCCEEDED", "action_executed", reply)

    def run_failed(conn: Connection, error: str) -> None:
        _finish_run(conn, row.run_id, "FAILED", "tool_failed", replies.failed_reply(tool))

    # The arguments come from the invocation row, and check 4 showed they match the approval.
    ctx = ToolContext(approver.id, row.run_id, row.idempotency_key, request_id, approval_id=row.id)
    done = perform(
        engine,
        invocation_id=row.invocation_id,
        tool=tool,
        fn=APPROVED_TOOLS[tool],
        args=row.args,
        ctx=ctx,
        on_success=run_succeeded,
        on_failure=run_failed,
    )
    return Decided("APPROVED", done.status, done.result, done.error, done.ran)


def _settled(row, approver: Actor, wanted: str) -> Decided:
    """The approval is no longer PENDING. The same decision by the same person gets the stored
    result back (a repeat is harmless). Anything else is refused: a decision is never revised."""
    if row.status == "EXPIRED":
        raise AlreadyDecided("expired")
    if row.status == wanted and row.decided_by == approver.id:
        return Decided(row.status, row.invocation_status, row.result, row.error, ran=False)
    raise AlreadyDecided("already_decided")


def decide_approval(
    engine: Engine,
    approver: Actor,
    approval_id: int,
    decision: str,
    *,
    note: str | None = None,
    request_id: str | None = None,
) -> Decided:
    """Approve or reject. See the module note for the five checks and the compare-and-set.

    Raises ApprovalNotFound, SelfApproval, ArgumentsChanged and AlreadyDecided. When it raises,
    nothing was executed.
    """
    if decision not in (APPROVE, REJECT):
        raise ValueError("decision must be 'approve' or 'reject'")
    wanted = "APPROVED" if decision == APPROVE else "REJECTED"

    for _ in range(2):  # a lost compare-and-set means "look again", and one look is enough
        with engine.connect() as conn:
            row = conn.execute(_LOAD, {"id": approval_id}).first()
        # Check 1: the role. A stranger gets the same answer as for an id that does not exist.
        if row is None or not approver.is_active or approver.role != row.required_role:
            raise ApprovalNotFound
        # Check 2: not the requester.
        if approver.id == row.requested_by:
            _refuse(engine, approver, row, "own_request", request_id)
            raise SelfApproval
        # Check 3: still pending and not expired.
        if row.status != "PENDING":
            return _settled(row, approver, wanted)
        if row.expired:
            _expire(engine, row, request_id)
            raise AlreadyDecided("expired")
        # Check 4: the arguments are the ones that were approved.
        if decision == APPROVE and args_hash(row.args) != row.args_hash:
            _refuse(engine, approver, row, "arguments_changed", request_id)
            raise ArgumentsChanged
        # Check 5, the audit row, is written inside the decision's own transaction.
        if decision == APPROVE:
            decided = _approve(engine, approver, row, note, request_id)
        else:
            decided = _reject(engine, approver, row, note, request_id)
        if decided is not None:
            return decided
    raise AlreadyDecided("already_decided")


def expire_pending_approvals(
    engine: Engine, *, request_id: str | None = None, batch: int = 500
) -> int:
    """Close every overdue PENDING approval as EXPIRED. Returns how many this call closed.

    Runs at application start, before any approval is listed or decided, and every 60 seconds
    from the sweeper thread. Safe to run twice and safe to race a late decision: each approval is
    one compare-and-set, so it is closed exactly once. Nothing is ever executed here.
    """
    with engine.connect() as conn:
        overdue = conn.execute(_OVERDUE, {"batch": batch}).all()
    expired = 0
    for row in overdue:
        try:
            expired += _expire(engine, row, request_id)
        except ExecutorError:
            # One inconsistent row must not stop the rest. The id is safe to log.
            log.warning("could not expire approval %s", row.id)
    return expired