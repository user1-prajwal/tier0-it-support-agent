"""Writing the run trace. Each step is committed on its own, so a crash keeps what happened.

Summaries are short on purpose: ids, counts and scores, never document text or the question.
"""

import logging
from dataclasses import dataclass

from sqlalchemy import Engine, text

_INSERT = text(
    """
    INSERT INTO run_steps (run_id, seq, step_type, input_summary, output_summary, latency_ms,
                           tokens_in, tokens_out, provider, model, trust_class, cached, error)
    VALUES (:run_id, :seq, :step_type, :input_summary, :output_summary, :latency_ms,
            :tokens_in, :tokens_out, :provider, :model, :trust_class, :cached, :error)
    """
)
_MAX_TEXT = 500
log = logging.getLogger(__name__)


def _clip(value: str | None) -> str | None:
    return None if value is None else value[:_MAX_TEXT]


def record_step(
    engine: Engine,
    run_id: int,
    seq: int,
    step_type: str,
    *,
    input_summary: str | None = None,
    output_summary: str | None = None,
    latency_ms: float | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    provider: str | None = None,
    model: str | None = None,
    trust_class: str | None = None,
    cached: bool = False,
    error: str | None = None,
) -> None:
    params = {
        "run_id": run_id,
        "seq": seq,
        "step_type": step_type,
        "input_summary": _clip(input_summary),
        "output_summary": _clip(output_summary),
        "latency_ms": latency_ms,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "provider": provider,
        "model": model,
        "trust_class": trust_class,
        "cached": cached,
        "error": _clip(error),
    }
    with engine.begin() as conn:
        conn.execute(_INSERT, params)
    # After the commit, so a logged step is a stored step. Sizes and timing only: the summaries
    # and the error text stay in the database.
    log.info(
        "step",
        extra={
            "run_id": run_id,
            "step": step_type,
            "latency_ms": None if latency_ms is None else round(latency_ms, 1),
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "provider": provider,
            "model": model,
        },
    )


@dataclass(frozen=True)
class StepRow:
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


_STEPS = text(
    """
    SELECT seq, step_type, input_summary, output_summary, latency_ms, tokens_in, tokens_out,
           provider, model, trust_class, cached, error
    FROM run_steps
    WHERE run_id = :run_id
    ORDER BY seq
    """
)


def list_steps(engine: Engine, run_id: int) -> list[StepRow]:
    """The steps of one run, in order. The caller has already checked that the run is theirs."""
    with engine.connect() as conn:
        return [StepRow(*row) for row in conn.execute(_STEPS, {"run_id": run_id}).all()]