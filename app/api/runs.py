"""GET /runs and GET /runs/{id}: a person reads their own runs and the steps behind them.

Read-only, and only ever the caller's own runs. Someone else's run looks exactly like a run that
does not exist (404, the same body), so run ids cannot be probed.

What a step shows is what the run trace stored: counts, scores, timing, provider and its trust
class. Summaries never hold document text or the question (app/db/run_steps.py). The retrieve
step lists the chunk ids that were kept; they were chunks this person could read when the run
happened.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import Engine

from app.api.http import stored_reply
from app.auth.deps import current_user
from app.db.run_steps import list_steps
from app.db.runs import get_run_detail, list_runs
from app.db.session import get_engine
from app.db.users import User

router = APIRouter()

NOT_FOUND = "No such run."


class RunSummaryOut(BaseModel):
    id: int
    question: str
    status: str
    outcome: str | None
    started_at: str
    finished_at: str | None


class StepOut(BaseModel):
    seq: int
    step_type: str
    input_summary: str | None
    output_summary: str | None
    latency_ms: float | None
    tokens_in: int | None
    tokens_out: int | None
    provider: str | None
    model: str | None
    trust_class: str | None
    cached: bool
    error: str | None


class RunOut(RunSummaryOut):
    reply: dict[str, Any] | None  # null while the run is still RUNNING
    request_id: str | None
    provider: str | None
    model: str | None
    total_tokens: int | None
    steps: list[StepOut]


def _iso(value) -> str | None:
    return None if value is None else value.isoformat()


@router.get("/runs")
def my_runs(
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[RunSummaryOut]:
    return [
        RunSummaryOut(
            id=r.id,
            question=r.question,
            status=r.status,
            outcome=r.outcome,
            started_at=r.started_at.isoformat(),
            finished_at=_iso(r.finished_at),
        )
        for r in list_runs(engine, user_id=user.id, limit=limit)
    ]


@router.get("/runs/{run_id}")
def one_run(
    run_id: int,
    user: Annotated[User, Depends(current_user)],
    engine: Annotated[Engine, Depends(get_engine)],
) -> RunOut:
    run = get_run_detail(engine, run_id, user_id=user.id)
    if run is None:  # missing and someone else's look the same
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return RunOut(
        id=run.id,
        question=run.question,
        status=run.status,
        outcome=run.outcome,
        started_at=run.started_at.isoformat(),
        finished_at=_iso(run.finished_at),
        reply=stored_reply(run.status, run.result),
        request_id=run.request_id,
        provider=run.provider,
        model=run.model,
        total_tokens=run.total_tokens,
        steps=[StepOut(**vars(s)) for s in list_steps(engine, run.id)],
    )