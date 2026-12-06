"""The approvals inbox: GET /approvals and POST /approvals/{id}/decision.

This layer does HTTP things only. Who may decide what is decided in app/policy/approvals.py:
the role, not-the-requester, still-pending and same-arguments checks all happen there, with one
compare-and-set for the decision itself. Nothing in the request body says who is deciding.
"""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine

from app.auth.deps import current_user
from app.db.approvals import list_pending_for
from app.db.session import get_engine
from app.db.users import User
from app.policy.approvals import (
    AlreadyDecided,
    ApprovalNotFound,
    ArgumentsChanged,
    SelfApproval,
    decide_approval,
)

router = APIRouter()

NOT_FOUND = "No such approval."
SELF_DECISION = "You cannot decide your own request."
CONFLICT_MESSAGES = {
    "already_decided": "This request has already been decided.",
    "expired": "This request expired before it was decided.",
    "arguments_changed": "The request changed after it was made. Nothing was run.",
}


class PendingItem(BaseModel):
    id: int
    tool: str
    required_role: str
    requested_by: str
    args: dict[str, Any]
    requested_at: str
    expires_at: str


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # who is deciding is never taken from the body
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)


class DecisionResponse(BaseModel):
    approval_id: int
    approval_status: str
    invocation_status: str
    result: dict[str, Any] | None


def _conflict(reason: str) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT, {"reason": reason, "message": CONFLICT_MESSAGES[reason]}
    )


@router.get("/approvals")
def pending_approvals(
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> list[PendingItem]:
    """Requests waiting for this person's role. A person without an approver role gets []."""
    return [
        PendingItem(
            id=item.id,
            tool=item.tool,
            required_role=item.required_role,
            requested_by=item.requested_by,
            args=item.args,
            requested_at=item.requested_at.isoformat(),
            expires_at=item.expires_at.isoformat(),
        )
        for item in list_pending_for(engine, role=user.role, user_id=user.id)
    ]


@router.post("/approvals/{approval_id}/decision")
def decide(
    approval_id: int,
    body: DecisionRequest,
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> DecisionResponse:
    try:
        decided = decide_approval(engine, user, approval_id, body.decision, note=body.note)
    except ApprovalNotFound:
        # A missing id and a role mismatch look the same, so ids cannot be probed.
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND) from None
    except SelfApproval:
        raise HTTPException(status.HTTP_403_FORBIDDEN, SELF_DECISION) from None
    except ArgumentsChanged:
        raise _conflict("arguments_changed") from None
    except AlreadyDecided as exc:
        raise _conflict(exc.reason) from None
    return DecisionResponse(
        approval_id=approval_id,
        approval_status=decided.approval_status,
        invocation_status=decided.invocation_status,
        result=decided.result,
    )