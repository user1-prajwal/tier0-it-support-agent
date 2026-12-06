"""The knowledge-question flow (BRIEF Flow A): retrieve, gate, answer, record.

Also the pieces every flow shares: the Pipeline, the run trace, and the way a crash is recorded.
Which flow a question takes is decided in handle.py. Not built, by decision: the query rewrite
after a gate failure (see decision note 0006). This module calls retrieval and the answer layer.
It contains neither retrieval logic nor prompt logic.
"""

import contextlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import Engine

from app.answer.generate import AnswerResult, ContextChunk, generate_answer
from app.db.run_steps import record_step
from app.db.runs import Run, finish_run
from app.db.users import User
from app.llm.client import LLMResult
from app.llm.deadline import DeadlineLLM
from app.retrieval.embedder import Embedder
from app.retrieval.gate import gate_passes
from app.retrieval.rerank import Reranker
from app.retrieval.retrieve import retrieve

INTERNAL_ERROR_MESSAGE = "Something went wrong while handling your question."


@dataclass(frozen=True)
class Pipeline:
    """Everything the flow needs, passed in. Tests pass a FakeLLM and a scripted reranker."""

    engine: Engine
    embedder: Embedder
    reranker: Reranker
    llm: Any  # anything with .chat(): the real chain or a FakeLLM
    gate_threshold: float
    trust_classes: Mapping[str, str] = field(default_factory=dict)  # provider name -> class
    # Optional. Given an opaque scope string, returns the client for the ANSWER call: `llm`
    # wrapped in a cache. None means use `llm` as it is. Other calls never get a cache.
    llm_for_answers: Callable[[str], Any] | None = None
    # Total active processing time for one run (BRIEF section 10). Tests pass their own clock.
    run_deadline_s: float = 60.0
    clock: Callable[[], float] = time.monotonic
    # How long a request for approval stays open before it expires (BRIEF section 8).
    approval_ttl: timedelta = timedelta(hours=24)


def to_public(result: AnswerResult) -> dict[str, Any]:
    """The only shape ever stored as a run's result and returned to the user."""
    return {
        "status": result.status,
        "message": result.message,
        "citations": [
            {
                "number": c.number,
                "title": c.title,
                "heading_path": c.heading_path,
                "document_id": c.document_id,
                "chunk_id": c.chunk_id,
            }
            for c in result.citations
        ],
        "ticket_offer": result.ticket_offer,
    }


class Trace:
    """The steps of one run. Every flow of a run shares ONE Trace: (run_id, seq) is unique."""

    def __init__(self, engine: Engine, run_id: int) -> None:
        self._engine, self._run_id, self._seq = engine, run_id, 0

    def step(self, step_type: str, **fields: Any) -> None:
        self._seq += 1
        record_step(self._engine, self._run_id, self._seq, step_type, **fields)


def _ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000


def _run_status(result: AnswerResult) -> str:
    # A degraded reply still gives the user their readable sources, so the run succeeded.
    return "ABSTAINED" if result.status == "abstained" else "SUCCEEDED"


def record_llm_calls(
    trace: Trace, pipe: Pipeline, calls: list[LLMResult], purpose: str | None = None
) -> None:
    """One trace step per model call: sizes, timing and where it went, never the text."""
    for call in calls:
        trace.step(
            "llm",
            input_summary=purpose,
            tokens_in=call.tokens_in,
            tokens_out=call.tokens_out,
            latency_ms=call.latency_ms,
            provider=call.provider,
            model=call.model,
            # A cache hit sends nothing anywhere, so it is local whatever provider first answered.
            trust_class="local" if call.cached else pipe.trust_classes.get(call.provider),
            cached=call.cached,
        )


def fail_run(pipe: Pipeline, trace: Trace, run: Run, exc: Exception) -> None:
    """Record a crash, never leave a run saying RUNNING forever. Only the exception type is
    stored: its message could contain user or document text. Does nothing for a run that is
    no longer RUNNING (waiting for approval, or already finished)."""
    with contextlib.suppress(Exception):
        trace.step("error", error=type(exc).__name__)
        finish_run(
            pipe.engine,
            run.id,
            status="FAILED",
            outcome="internal_error",
            result={
                "status": "failed",
                "message": INTERNAL_ERROR_MESSAGE,
                "citations": [],
                "ticket_offer": False,
            },
        )


def _flow(
    pipe: Pipeline, user: User, run: Run, trace: Trace, deadline_at: float
) -> AnswerResult:
    started = time.perf_counter()
    hits = retrieve(pipe.engine, pipe.embedder, pipe.reranker, run.question, user.group_ids)
    top = ", ".join(f"{h.chunk_id}:{h.rerank_score}" for h in hits[:5])
    trace.step(
        "retrieve",
        input_summary=f"groups={len(user.group_ids)}",
        output_summary=f"{len(hits)} kept [{top}]",
        latency_ms=_ms(started),
    )

    best = hits[0].rerank_score if hits else None
    passed = gate_passes(best, threshold=pipe.gate_threshold)
    verdict = "pass" if passed else "fail"
    trace.step("gate", output_summary=f"{verdict} best={best} threshold={pipe.gate_threshold}")
    if not passed:
        return AnswerResult("abstained", "no_relevant_context", None, ())  # no LLM call at all

    chunks = [
        ContextChunk(str(h.chunk_id), str(h.document_id), h.title, h.heading_path, h.text)
        for h in hits
    ]
    base = pipe.llm if pipe.llm_for_answers is None else pipe.llm_for_answers(f"user:{user.id}")
    # Every answer call, the regeneration included, must fit in what is left of the run. When it
    # does not, generate_answer falls back to degraded mode (the readable sources, no answer).
    llm = DeadlineLLM(base, lambda: deadline_at - pipe.clock())
    result = generate_answer(llm, run.question, chunks)
    record_llm_calls(trace, pipe, result.llm_calls)
    if result.error:  # all providers failed, or the citation check failed twice
        trace.step("answer_check", output_summary=result.outcome, error=result.error)
    return result


def answer_question(
    pipe: Pipeline,
    user: User,
    run: Run,
    *,
    trace: Trace | None = None,
    deadline_at: float | None = None,
) -> dict[str, Any]:
    """Run one knowledge question to the end and store the outcome on the run.

    Only the user's groups reach retrieval. No identity reaches the LLM. When handle.py has
    already done work for this run it passes its trace and deadline, so the steps stay in one
    sequence and the run's total time is still bounded by one deadline.
    """
    trace = trace or Trace(pipe.engine, run.id)
    if deadline_at is None:
        deadline_at = pipe.clock() + pipe.run_deadline_s
    try:
        result = _flow(pipe, user, run, trace, deadline_at)
    except Exception as exc:
        fail_run(pipe, trace, run, exc)
        raise

    public = to_public(result)
    calls = result.llm_calls
    finish_run(
        pipe.engine,
        run.id,
        status=_run_status(result),
        outcome=result.outcome,
        result=public,
        provider=calls[-1].provider if calls else None,
        model=calls[-1].model if calls else None,
        total_tokens=sum(c.tokens_in + c.tokens_out for c in calls) if calls else None,
    )
    return public