"""One question, one run: choose the flow and carry it through (BRIEF section 6).

    out_of_scope   a fixed reply, no further model call
    action         the action flow (actions.py). If the plan says no tool fits, the question
                   is answered from the documents instead
    knowledge      the knowledge flow (runner.answer_question)

All flows of one run share one trace and one deadline. A crash anywhere is recorded as a FAILED
run (fail_run) and re-raised, so the caller answers 500 and no run is left saying RUNNING.
"""

from typing import Any

from app.db.runs import Run, finish_run
from app.db.users import User
from app.llm.deadline import DeadlineLLM
from app.orchestrator.actions import act_on_question
from app.orchestrator.intent import ACTION, OUT_OF_SCOPE, OUT_OF_SCOPE_MESSAGE, classify_intent
from app.orchestrator.runner import Pipeline, Trace, answer_question, fail_run, record_llm_calls


def _out_of_scope(pipe: Pipeline, run: Run) -> dict[str, Any]:
    reply = {
        "status": "out_of_scope",
        "message": OUT_OF_SCOPE_MESSAGE,
        "citations": [],
        "ticket_offer": False,
    }
    finish_run(pipe.engine, run.id, status="ABSTAINED", outcome="out_of_scope", result=reply)
    return reply


def handle_question(pipe: Pipeline, user: User, run: Run) -> dict[str, Any]:
    trace = Trace(pipe.engine, run.id)
    deadline_at = pipe.clock() + pipe.run_deadline_s
    try:
        router = DeadlineLLM(pipe.llm, lambda: deadline_at - pipe.clock())  # never cached
        intent = classify_intent(router, run.question)
        record_llm_calls(trace, pipe, intent.llm_calls, "intent")
        trace.step("intent", output_summary=f"{intent.kind} via {intent.source}")

        if intent.kind == OUT_OF_SCOPE:
            return _out_of_scope(pipe, run)
        if intent.kind == ACTION:
            reply = act_on_question(pipe, user, run, trace, deadline_at)
            if reply is not None:
                return reply
    except Exception as exc:
        fail_run(pipe, trace, run, exc)
        raise
    # answer_question has its own crash handling, so it is outside the try block above.
    return answer_question(pipe, user, run, trace=trace, deadline_at=deadline_at)