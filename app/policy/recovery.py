"""Recovery of a stuck invocation (BRIEF section 8, "At-most-once and UNCERTAIN").

If the process dies after an invocation was set to EXECUTING and before its result was stored,
the row stays EXECUTING. Nobody can tell whether the tool's change happened, so this routine
marks the invocation UNCERTAIN, fails its run with the outcome `execution_uncertain`, writes an
audit row, and NEVER runs the tool again. A human decides what to do. That trades availability
for safety: a second run could unlock or grant twice, or create a second ticket.

`older_than` is how long an invocation must have been EXECUTING before it counts as stuck. Use a
generous value in the periodic sweep so a slow but live tool is left alone, and zero at
start-up, when this process knows nothing from an earlier run can still be working (one
worker process is assumed, as in this project's Docker setup).

If a worker is in fact still alive, its final compare-and-set (EXECUTING to SUCCEEDED) finds the
row already UNCERTAIN and matches nothing: executor.perform raises LostClaim and the worker's
transaction, change included, is rolled back. So a change never lands after the record says
"uncertain".
"""

import json
from datetime import timedelta

from sqlalchemy import Engine, text

from app.db.audit import record_audit
from app.policy import replies

_STUCK = text(
    """
    SELECT id, run_id, tool FROM tool_invocations
    WHERE status = 'EXECUTING' AND started_at <= now() - make_interval(secs => :older_than_seconds)
    ORDER BY id
    """
)
_MARK = text(
    """
    UPDATE tool_invocations SET status = 'UNCERTAIN', finished_at = now()
    WHERE id = :id AND status = 'EXECUTING'
    RETURNING id
    """
)
_FAIL_RUN = text(
    """
    UPDATE runs
    SET status = 'FAILED', outcome = 'execution_uncertain', result = CAST(:result AS jsonb),
        finished_at = now()
    WHERE id = :id AND status IN ('RUNNING', 'AWAITING_APPROVAL')
    """
)


def recover_stuck_invocations(
    engine: Engine, *, older_than: timedelta, request_id: str | None = None
) -> int:
    """Mark every invocation stuck in EXECUTING for at least `older_than` as UNCERTAIN.

    Returns how many it marked. Safe to run twice, and safe to run while requests are being
    served: each invocation is one compare-and-set in its own transaction.
    """
    with engine.connect() as conn:
        stuck = conn.execute(_STUCK, {"older_than_seconds": older_than.total_seconds()}).all()
    marked = 0
    for row in stuck:
        with engine.begin() as conn:
            if conn.execute(_MARK, {"id": row.id}).first() is None:
                continue  # it finished, or another sweep got there first
            result = json.dumps(replies.uncertain_reply())
            conn.execute(_FAIL_RUN, {"id": row.run_id, "result": result})
            record_audit(
                conn,
                actor_id=None,  # the system acted
                event_type="invocation_uncertain",
                object_type="tool_invocation",
                object_id=row.id,
                detail={"tool": row.tool, "run_id": row.run_id},
                request_id=request_id,
            )
        marked += 1
    return marked