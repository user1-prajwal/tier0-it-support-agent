"""Running a tool that needs no human approval (BRIEF section 8: T0 read-only, T1 low-risk write).

`execute_allowed` is the only way in. It asks decide() again itself and runs the tool only when
the answer is ALLOW, so a tool that needs an approval can never be run from here.

Three short transactions, and why there are three:

  A. Insert the invocation (PROPOSED) and move it to EXECUTING with a compare-and-set. This
     commits BEFORE the tool runs. Two callers racing here cannot both win: the loser's UPDATE
     matches no row. If the process dies later, the row says EXECUTING, which is how a crash
     is noticed: app/policy/recovery.py marks such a row UNCERTAIN.
  B. Run the tool, write its audit row, and set SUCCEEDED with the result. One commit: the
     change, its audit row and the status all exist or none of them does.
  C. Only if the tool raised: B was rolled back, so nothing half-done is left. Set FAILED and
     write one audit row. The error recorded is the exception's class name, never its text,
     because that text can contain what the user typed.

A retry or a replay finds the existing row and returns its stored state. It never runs the tool
a second time. The invocation key is sha256(run | tool | canonical args), unique in the table.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, Engine, text

from app.db.audit import record_audit
from app.db.tickets import create_ticket_in
from app.policy.engine import Actor, Decision, decide
from app.policy.keys import args_hash, invocation_key
from app.policy.sim import account_status, grant_group, service_status, unlock_account


class ExecutorError(Exception):
    """Base class. Messages are fixed text: they never repeat what the user or the model typed."""


class NotExecutable(ExecutorError):
    """decide() did not say ALLOW (or the tool is not one this path runs). Nothing was written."""

    def __init__(self, decision: Decision | None = None):
        super().__init__("this action does not run without approval")
        self.decision = decision


class UnknownRun(ExecutorError):
    """The run does not exist or belongs to another user."""

    def __init__(self):
        super().__init__("no such run for this user")


class ActionConflict(ExecutorError):
    """The run already carries a different action. A run carries at most one."""

    def __init__(self):
        super().__init__("this run already carries a different action")


class LostClaim(ExecutorError):
    """The invocation left EXECUTING while we worked (for example the recovery step marked it)."""

    def __init__(self):
        super().__init__("the invocation was changed by someone else while it ran")


@dataclass(frozen=True)
class Execution:
    status: str  # SUCCEEDED or FAILED for the caller that ran it. Otherwise the stored status
    result: dict[str, Any] | None
    error: str | None
    ran: bool  # True only for the one caller that actually ran the tool


@dataclass(frozen=True)
class ToolContext:
    actor_id: int  # the signed-in user, from the session, never from the plan
    run_id: int
    key: str  # the invocation key: also the idempotency key of what the tool writes
    request_id: str | None
    approval_id: int | None = None  # set when a human approval authorised this run of the tool


# --- the tools. Each takes an open connection, so its work joins transaction B ----------------

_COMMENT = text(
    """
    INSERT INTO ticket_comments (ticket_id, author_id, body, idempotency_key)
    VALUES (:ticket_id, :author_id, :body, :key)
    ON CONFLICT (author_id, idempotency_key) DO NOTHING
    RETURNING id
    """
)
_COMMENT_EXISTING = text(
    "SELECT id FROM ticket_comments WHERE author_id = :author_id AND idempotency_key = :key"
)
_TOUCH_TICKET = text("UPDATE tickets SET updated_at = now() WHERE id = :ticket_id")


def _check_service_status(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    return service_status(conn, args["service"])


def _get_account_status(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    return account_status(conn, args["username"])


def _create_ticket(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    ticket, created = create_ticket_in(
        conn,
        created_by=ctx.actor_id,
        summary=args["summary"],
        description=args["description"],
        category=args["category"],
        source_run_id=ctx.run_id,
        idempotency_key=ctx.key,
        request_id=ctx.request_id,
    )
    return {"ticket_id": ticket.id, "created": created}


def _update_ticket(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    params = {
        "ticket_id": args["ticket_id"],
        "author_id": ctx.actor_id,
        "body": args["comment"],
        "key": ctx.key,
    }
    comment_id = conn.execute(_COMMENT, params).scalar()
    if comment_id is not None:
        conn.execute(_TOUCH_TICKET, params)
        # Ids only, never the comment text: audit rows are readable by more people than tickets.
        record_audit(
            conn,
            actor_id=ctx.actor_id,
            event_type="ticket_commented",
            object_type="ticket",
            object_id=args["ticket_id"],
            detail={"comment_id": comment_id, "run_id": ctx.run_id},
            request_id=ctx.request_id,
        )
    else:  # this key was already used: report the comment that exists, add nothing
        comment_id = conn.execute(_COMMENT_EXISTING, params).scalar_one()
    return {"ticket_id": args["ticket_id"], "comment_id": comment_id}


def _unlock_account(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    result = unlock_account(conn, args["username"])
    # The actor is the approver: they authorised the change. The approval row names the requester.
    record_audit(
        conn,
        actor_id=ctx.actor_id,
        event_type="account_unlocked",
        object_type="sim_account",
        object_id=args["username"],
        detail={"run_id": ctx.run_id, "approval_id": ctx.approval_id},
        request_id=ctx.request_id,
    )
    return result


def _request_group_access(conn: Connection, ctx: ToolContext, args: dict) -> dict:
    result = grant_group(conn, args["username"], args["sim_group"])
    record_audit(
        conn,
        actor_id=ctx.actor_id,
        event_type="group_access_granted",
        object_type="sim_account",
        object_id=args["username"],
        detail={
            "run_id": ctx.run_id,
            "approval_id": ctx.approval_id,
            "sim_group": args["sim_group"],
        },
        request_id=ctx.request_id,
    )
    return result


Tool = Callable[[Connection, ToolContext, dict], dict]
# Exactly the T0 and T1 tools of the registry. A test fails if the two lists ever differ.
TOOLS: dict[str, Tool] = {
    "check_service_status": _check_service_status,
    "get_account_status": _get_account_status,
    "create_ticket": _create_ticket,
    "update_ticket": _update_ticket,
}
# Exactly the T2 tools. They are NOT in TOOLS, so execute_allowed can never run them: only an
# approved decision (app/policy/approvals.py) reaches these.
APPROVED_TOOLS: dict[str, Tool] = {
    "unlock_account": _unlock_account,
    "request_group_access": _request_group_access,
}

# --- the invocation row -----------------------------------------------------------------------

_RUN_OWNER = text("SELECT 1 FROM runs WHERE id = :run_id AND user_id = :user_id")
# No conflict target on purpose: the row is unique by run_id AND by key, and either clash means
# "this action was already proposed".
_PROPOSE = text(
    """
    INSERT INTO tool_invocations (run_id, tool, args, args_hash, idempotency_key)
    VALUES (:run_id, :tool, CAST(:args AS jsonb), :args_hash, :key)
    ON CONFLICT DO NOTHING
    """
)
_CURRENT = text(
    "SELECT id, tool, args_hash, status, result, error FROM tool_invocations WHERE run_id = :run_id"
)
_CLAIM = text(
    """
    UPDATE tool_invocations SET status = 'EXECUTING', started_at = now()
    WHERE id = :id AND status = 'PROPOSED'
    RETURNING id
    """
)
_SUCCEED = text(
    """
    UPDATE tool_invocations
    SET status = 'SUCCEEDED', result = CAST(:result AS jsonb), finished_at = now()
    WHERE id = :id AND status = 'EXECUTING'
    RETURNING id
    """
)
_FAIL = text(
    """
    UPDATE tool_invocations SET status = 'FAILED', error = :error, finished_at = now()
    WHERE id = :id AND status = 'EXECUTING'
    RETURNING id
    """
)
_TICKET_OWNER = text("SELECT created_by FROM tickets WHERE id = :ticket_id")


def _ticket_owner(engine: Engine, args: dict) -> int | None:
    ticket_id = args.get("ticket_id")
    if isinstance(ticket_id, bool) or not isinstance(ticket_id, int):
        return None  # decide() treats "no owner" as "no such ticket"
    with engine.connect() as conn:
        return conn.execute(_TICKET_OWNER, {"ticket_id": ticket_id}).scalar()


def decision_for(engine: Engine, user: Actor, tool: str, args: dict[str, Any]) -> Decision:
    """What decide() says for this user and plan, with the ticket's owner read from the database.

    The one place that knows how to look the owner up, so the caller that asks "may I?" and the
    executor that asks again before running cannot disagree about whose ticket it is.
    """
    return decide(user, tool, args, ticket_owner_id=_ticket_owner(engine, args))


def propose_invocation(
    conn: Connection, user_id: int, run_id: int, tool: str, args: dict, key: str
):
    """Insert the invocation as PROPOSED, or find the one this run already has. Returns its row.

    Raises UnknownRun (the run is not this user's) and ActionConflict (the run already carries
    a different action). The caller owns the transaction.
    """
    wanted_hash = args_hash(args)
    if conn.execute(_RUN_OWNER, {"run_id": run_id, "user_id": user_id}).first() is None:
        raise UnknownRun
    conn.execute(
        _PROPOSE,
        {
            "run_id": run_id,
            "tool": tool,
            "args": json.dumps(args),
            "args_hash": wanted_hash,
            "key": key,
        },
    )
    row = conn.execute(_CURRENT, {"run_id": run_id}).one()
    if row.tool != tool or row.args_hash != wanted_hash:
        raise ActionConflict
    return row


def _claim(engine: Engine, user_id: int, run_id: int, tool: str, args: dict, key: str):
    """Transaction A. Returns (invocation row, True) for the one caller that may run the tool."""
    with engine.begin() as conn:
        row = propose_invocation(conn, user_id, run_id, tool, args, key)
        won = conn.execute(_CLAIM, {"id": row.id}).first() is not None
        if not won:
            # Report where it stands now: a concurrent caller may have moved it on.
            row = conn.execute(_CURRENT, {"run_id": run_id}).one()
    return row, won


def perform(
    engine: Engine,
    *,
    invocation_id: int,
    tool: str,
    fn: Tool,
    args: dict,
    ctx: ToolContext,
    on_success: Callable[[Connection, dict], None] | None = None,
    on_failure: Callable[[Connection, str], None] | None = None,
) -> Execution:
    """Transactions B and C, for an invocation this caller has ALREADY moved to EXECUTING.

    on_success runs inside B, on_failure inside C: the approval path uses them to finish the run
    in the same commit as the result, so a run never says "done" without the action's record.
    """
    try:
        with engine.begin() as conn:  # transaction B
            result = fn(conn, ctx, args)
            done = conn.execute(_SUCCEED, {"id": invocation_id, "result": json.dumps(result)})
            if done.first() is None:
                raise LostClaim
            if on_success is not None:
                on_success(conn, result)
    except Exception as exc:  # SystemExit and KeyboardInterrupt are not caught: they end the run
        error = type(exc).__name__
        with engine.begin() as conn:  # transaction C
            if conn.execute(_FAIL, {"id": invocation_id, "error": error}).first() is None:
                raise LostClaim from None
            record_audit(
                conn,
                actor_id=ctx.actor_id,
                event_type="tool_failed",
                object_type="tool_invocation",
                object_id=invocation_id,
                detail={"tool": tool, "run_id": ctx.run_id, "error": error},
                request_id=ctx.request_id,
            )
            if on_failure is not None:
                on_failure(conn, error)
        return Execution("FAILED", None, error, ran=True)
    return Execution("SUCCEEDED", result, None, ran=True)


def execute_allowed(
    engine: Engine,
    user: Actor,
    run_id: int,
    tool: str,
    args: dict[str, Any],
    *,
    request_id: str | None = None,
    on_success: Callable[[Connection, dict], None] | None = None,
    on_failure: Callable[[Connection, str], None] | None = None,
) -> Execution:
    """Run a T0 or T1 tool once for this user. See the module note for the three transactions.

    on_success and on_failure are handed to perform(): they run inside transaction B or C, so the
    caller can finish the run in the same commit as the tool's result. They run only for the
    caller that actually ran the tool.

    Raises NotExecutable (decide() said no, or the tool is not runnable here), UnknownRun and
    ActionConflict. All three are raised before anything is changed.
    """
    # The policy decision is taken again here, from the signed-in user, so this function does
    # not depend on its caller having asked.
    decision = decision_for(engine, user, tool, args)
    if decision.kind != "ALLOW" or tool not in TOOLS:
        raise NotExecutable(decision)

    key = invocation_key(run_id, tool, args)
    row, won = _claim(engine, user.id, run_id, tool, args, key)
    if not won:  # a replay, a retry, or a loser of a race: report the stored state, run nothing
        return Execution(row.status, row.result, row.error, ran=False)

    ctx = ToolContext(user.id, run_id, key, request_id)
    return perform(
        engine,
        invocation_id=row.id,
        tool=tool,
        fn=TOOLS[tool],
        args=args,
        ctx=ctx,
        on_success=on_success,
        on_failure=on_failure,
    )