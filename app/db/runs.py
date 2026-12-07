"""Access to the runs table: idempotent creation and compare-and-set finishing. Plain SQL.

A run is created and committed BEFORE any work starts, so a replay of the same request finds
it. The unique index on (user_id, idempotency_key) is what makes two simultaneous identical
requests produce one run: the database decides, not our code.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Engine, text

from app.observability.context import current_request_id


class IdempotencyConflict(Exception):
    """The same user reused an Idempotency-Key with a different request body."""


@dataclass(frozen=True)
class Run:
    id: int
    user_id: int
    question: str
    status: str
    outcome: str | None
    result: dict[str, Any] | None


def hash_request(body: dict[str, Any]) -> str:
    """Stable fingerprint of a request body: key order and spacing do not change it."""
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# DO NOTHING (not DO UPDATE): a replay must never change the original run.
_INSERT = text(
    """
    INSERT INTO runs (user_id, question, idempotency_key, request_hash, request_id)
    VALUES (:user_id, :question, :key, :request_hash, :request_id)
    ON CONFLICT (user_id, idempotency_key) DO NOTHING
    RETURNING id
    """
)
_SELECT = text(
    """
    SELECT id, user_id, question, status, outcome, result, request_hash
    FROM runs
    WHERE user_id = :user_id AND idempotency_key = :key
    """
)
# Only a RUNNING run can be finished, and only once: zero rows means someone else got there.
_FINISH = text(
    """
    UPDATE runs
    SET status = :status, outcome = :outcome, result = CAST(:result AS jsonb),
        provider = :provider, model = :model, total_tokens = :total_tokens, finished_at = now()
    WHERE id = :id AND status = 'RUNNING'
    RETURNING id
    """
)
_GET = text(
    """
    SELECT id, user_id, question, status, outcome, result
    FROM runs
    WHERE id = :id AND user_id = :user_id
    """
)


def create_or_get_run(
    engine: Engine,
    *,
    user_id: int,
    idempotency_key: str,
    question: str,
    request_hash: str,
    request_id: str | None = None,
) -> tuple[Run, bool]:
    """Return (run, created). created is False for a replay.

    Raises IdempotencyConflict when the key exists for this user with a different body.
    The key is looked up only inside this user's scope, so it can never match another
    user's run.
    """
    if request_id is None:  # the request being handled
        request_id = current_request_id()
    params = {
        "user_id": user_id,
        "key": idempotency_key,
        "question": question,
        "request_hash": request_hash,
        "request_id": request_id,
    }
    with engine.begin() as conn:
        created = conn.execute(_INSERT, params).first() is not None
        # If another transaction is inserting the same key right now, the INSERT above waited
        # for it to commit, so this SELECT already sees the committed row.
        row = conn.execute(_SELECT, params).one()
    if row.request_hash != request_hash:
        raise IdempotencyConflict(idempotency_key)
    run = Run(row.id, row.user_id, row.question, row.status, row.outcome, row.result)
    return run, created


def finish_run_in(
    conn: Connection,
    run_id: int,
    *,
    status: str,
    outcome: str,
    result: dict[str, Any],
    provider: str | None = None,
    model: str | None = None,
    total_tokens: int | None = None,
) -> bool:
    """Finish a RUNNING run on a connection the CALLER owns, so the caller can commit it in the
    same transaction as other work (an action's result and the run that reports it).
    Returns False if the run was no longer RUNNING."""
    params = {
        "id": run_id,
        "status": status,
        "outcome": outcome,
        "result": json.dumps(result),
        "provider": provider,
        "model": model,
        "total_tokens": total_tokens,
    }
    return conn.execute(_FINISH, params).first() is not None


def finish_run(
    engine: Engine,
    run_id: int,
    *,
    status: str,
    outcome: str,
    result: dict[str, Any],
    provider: str | None = None,
    model: str | None = None,
    total_tokens: int | None = None,
) -> bool:
    """Move a RUNNING run to its final state. Returns False if it was no longer RUNNING."""
    with engine.begin() as conn:
        return finish_run_in(
            conn,
            run_id,
            status=status,
            outcome=outcome,
            result=result,
            provider=provider,
            model=model,
            total_tokens=total_tokens,
        )


def get_run(engine: Engine, run_id: int, *, user_id: int) -> Run | None:
    """Read a run, but only if it belongs to this user. Someone else's run looks like no run."""
    with engine.connect() as conn:
        row = conn.execute(_GET, {"id": run_id, "user_id": user_id}).first()
    return Run(*row) if row else None


@dataclass(frozen=True)
class RunSummary:
    id: int
    question: str
    status: str
    outcome: str | None
    started_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class RunDetail:
    id: int
    question: str
    status: str
    outcome: str | None
    result: dict[str, Any] | None
    request_id: str | None
    provider: str | None
    model: str | None
    total_tokens: int | None
    started_at: datetime
    finished_at: datetime | None


# Newest first by id, not by time: ids only grow, and the clock of a laptop can step backwards.
_LIST = text(
    """
    SELECT id, question, status, outcome, started_at, finished_at
    FROM runs
    WHERE user_id = :user_id
    ORDER BY id DESC
    LIMIT :limit
    """
)
_DETAIL = text(
    """
    SELECT id, question, status, outcome, result, request_id, provider, model, total_tokens,
           started_at, finished_at
    FROM runs
    WHERE id = :id AND user_id = :user_id
    """
)


def list_runs(engine: Engine, *, user_id: int, limit: int) -> list[RunSummary]:
    """This user's runs, newest first. Nobody else's run can appear: the WHERE is the whole rule."""
    with engine.connect() as conn:
        rows = conn.execute(_LIST, {"user_id": user_id, "limit": limit}).all()
    return [RunSummary(*row) for row in rows]


def get_run_detail(engine: Engine, run_id: int, *, user_id: int) -> RunDetail | None:
    """One run with its timing and provider, only if it belongs to this user."""
    with engine.connect() as conn:
        row = conn.execute(_DETAIL, {"id": run_id, "user_id": user_id}).first()
    return RunDetail(*row) if row else None