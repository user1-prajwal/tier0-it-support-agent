"""Reading the approvals inbox. The decision itself is in app/policy/approvals.py.

This lives outside app/policy on purpose: showing who asked means reading the users table, and
the policy package never touches it (the boundary test checks that).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Engine, text

INBOX_LIMIT = 100


@dataclass(frozen=True)
class PendingApproval:
    id: int
    tool: str
    required_role: str
    requested_by: str  # the requester's email
    args: dict[str, Any]
    requested_at: datetime
    expires_at: datetime


# Only what this person could decide: the role the registry asked for, still pending, not past
# its expiry (the sweep closes those a little later), and never their own request.
_PENDING_FOR = text(
    """
    SELECT a.id, a.tool, a.required_role, u.email AS requested_by, i.args,
           a.created_at AS requested_at, a.expires_at
    FROM approvals a
    JOIN tool_invocations i ON i.id = a.invocation_id
    JOIN users u ON u.id = a.requested_by
    WHERE a.status = 'PENDING'
      AND a.expires_at > now()
      AND a.required_role = :role
      AND a.requested_by <> :user_id
    ORDER BY a.expires_at, a.id
    LIMIT :limit
    """
)


def list_pending_for(engine: Engine, *, role: str, user_id: int) -> list[PendingApproval]:
    with engine.connect() as conn:
        rows = conn.execute(
            _PENDING_FOR, {"role": role, "user_id": user_id, "limit": INBOX_LIMIT}
        ).all()
    return [PendingApproval(*row) for row in rows]