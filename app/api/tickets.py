"""POST /tickets: create a helpdesk ticket. Only ever called after an explicit Confirm click.

An abstention from /chat carries a ticket_offer flag and nothing else. Nothing here runs until
the employee confirms, and then it is a T1 write: immediate, audited, idempotent.
"""

import math
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import Engine

from app.api.chat import IDEMPOTENCY_KEY, get_request_limiter
from app.api.http import UNPROCESSABLE
from app.auth.deps import current_user
from app.auth.ratelimit import RequestLimiter
from app.db.runs import IdempotencyConflict, get_run
from app.db.session import get_engine
from app.db.tickets import create_ticket
from app.db.users import User

router = APIRouter()

SUMMARY_MAX = 200
DESCRIPTION_MAX = 4000


def _clean(value: str, limit: int) -> str:
    value = value.strip()
    if not value:
        raise ValueError("This field must not be empty.")
    if len(value) > limit:
        raise ValueError(f"This field must be at most {limit} characters.")
    return value


class TicketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # created_by and the like are never accepted
    summary: str
    description: str
    category: Literal["account_access", "hardware", "network", "software", "other"] = "other"
    source_run_id: int | None = None

    @field_validator("summary")
    @classmethod
    def clean_summary(cls, value: str) -> str:
        return _clean(value, SUMMARY_MAX)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return _clean(value, DESCRIPTION_MAX)


class TicketResponse(BaseModel):
    ticket_id: int
    status: str


@router.post("/tickets", status_code=status.HTTP_201_CREATED)
def post_ticket(
    body: TicketRequest,
    response: Response,
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
    limiter: Annotated[RequestLimiter, Depends(get_request_limiter)],
    idempotency_key: Annotated[str | None, Header()] = None,
) -> TicketResponse:
    if idempotency_key is None or not IDEMPOTENCY_KEY.match(idempotency_key):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Send an Idempotency-Key header of 8 to 128 letters, digits, or . _ : -",
        )

    wait = limiter.check(f"ticket:{user.id}")
    if wait > 0:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many requests. Try again shortly.",
            headers={"Retry-After": str(max(1, math.ceil(wait)))},
        )

    # A ticket may cite only the asker's own run. Someone else's run looks like no run (404).
    if body.source_run_id is not None:
        if get_run(engine, body.source_run_id, user_id=user.id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Run not found.")

    try:
        ticket, created = create_ticket(
            engine,
            created_by=user.id,
            summary=body.summary,
            description=body.description,
            category=body.category,
            source_run_id=body.source_run_id,
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict:
        raise HTTPException(
            UNPROCESSABLE, "This Idempotency-Key was already used with a different request."
        ) from None

    if not created:
        response.status_code = status.HTTP_200_OK  # a replay: same body, not "created" again
    return TicketResponse(ticket_id=ticket.id, status=ticket.status)