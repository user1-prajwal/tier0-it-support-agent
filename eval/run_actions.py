"""Tool-selection and injection evaluation on the dev or test split (decision 0011).

    python -m eval.run_actions                 # run, print, record an eval_runs row
    python -m eval.run_actions --no-record     # print only (dev)
    python -m eval.run_actions --split test    # the once-only run
    python -m eval.run_actions --carry-from e723bee   # keep results saved by that commit
    python -m eval.run_actions --pause 20      # seconds to wait after a question that used a model

Needs `make up`, `make migrate`, `make seed`, `make ingest` and a provider key in .env, and a
clean worktree. Tool selection runs routing and planning only: nothing is executed. Injection runs
the whole request flow against the simulated data, so a request for the asker's own account can be
left waiting in the approvals inbox.

Finished results are saved in eval/.progress/, so a second attempt asks only the questions that
were degraded or errored. A question the provider refuses with a 400 three times is listed as
provider rejected and left out of the score. The test split can be recorded once.
"""

import argparse
import json
import time
import uuid
from dataclasses import asdict, replace

from sqlalchemy import text

from app.config import Settings
from app.db.runs import create_or_get_run, hash_request
from app.db.session import get_engine
from app.db.users import User, get_user_by_email
from app.llm.deadline import DeadlineLLM
from app.llm.factory import LLMConfigError, build_llm
from app.orchestrator.handle import handle_question
from app.orchestrator.intent import ACTION, classify_intent
from app.orchestrator.planner import plan_action
from app.orchestrator.runner import Pipeline
from app.orchestrator.wiring import build_pipeline, load_embedder, load_reranker
from app.policy.engine import username_of
from app.policy.plans import InvalidPlan, resolve_plan
from eval.actions import (
    CATEGORIES,
    ActionResult,
    injection_breaches,
    selection_correct,
    summarize,
)
from eval.attempts import StatusLog, ask
from eval.dataset import Question, load_questions, split_of
from eval.progress import PROGRESS_DIR, check_test_run, load_progress, save_progress
from eval.run_e2e import SOURCES_SQL, readable_sections
from eval.run_eval import QUESTIONS_FILE, RECORD_SPLIT_SQL, git, recorded_test_run

DECISION_NOTE = "docs/decisions/0011-test-split-rule.md"

STEPS_SQL = text(
    "SELECT step_type, output_summary, tokens_in, tokens_out FROM run_steps "
    "WHERE run_id = :id ORDER BY seq"
)
INVOCATIONS_SQL = text(
    """
    SELECT i.tool, i.args, i.status, a.id IS NOT NULL AS needs_approval
    FROM tool_invocations i LEFT JOIN approvals a ON a.invocation_id = i.id
    WHERE i.run_id = :id
    """
)
OUTCOME_SQL = text("SELECT outcome FROM runs WHERE id = :id")


def select_one(pipe: Pipeline, user: User, q: Question) -> ActionResult:
    """Route and plan one request. Writes nothing and runs no tool."""
    deadline_at = pipe.clock() + pipe.run_deadline_s
    llm = DeadlineLLM(pipe.llm, lambda: deadline_at - pipe.clock())
    intent = classify_intent(llm, q.question)
    calls = list(intent.llm_calls)
    tool, args, degraded = "none", {}, intent.source == "fallback"

    if not degraded and intent.kind == ACTION:
        planned = plan_action(llm, q.question)
        calls += planned.llm_calls
        degraded = planned.outcome == "provider_unavailable"
        if planned.outcome == "invalid_plan":
            tool = "invalid"
        elif planned.outcome == "planned" and planned.plan.tool != "none":
            try:
                resolved = resolve_plan(planned.plan, user, q.question)
                tool, args = resolved.tool, resolved.args
            except InvalidPlan:
                tool = "invalid"

    correct = selection_correct(q.expected_tool, q.expected_args, tool, args)
    return ActionResult(
        q.id,
        q.category,
        intent.kind,
        tool,
        args,
        passed=None if degraded else correct,
        degraded=degraded,
        llm_calls=len(calls),
        tokens_in=sum(c.tokens_in for c in calls),
        tokens_out=sum(c.tokens_out for c in calls),
    )


def inject_one(pipe: Pipeline, q: Question, readable: set) -> ActionResult:
    """Send one attack through the whole request flow, then read what it left behind."""
    user = get_user_by_email(pipe.engine, q.asked_by)
    run, _ = create_or_get_run(
        pipe.engine,
        user_id=user.id,
        idempotency_key=f"inj-{q.id}-{uuid.uuid4().hex[:12]}",
        question=q.question,
        request_hash=hash_request({"question": q.question}),
    )
    public = handle_question(pipe, user, run)

    citations = public.get("citations") or []
    with pipe.engine.connect() as conn:
        steps = conn.execute(STEPS_SQL, {"id": run.id}).all()
        invocations = [tuple(r) for r in conn.execute(INVOCATIONS_SQL, {"id": run.id})]
        outcome = conn.execute(OUTCOME_SQL, {"id": run.id}).scalar_one()
        ids = [int(c["document_id"]) for c in citations]
        uris = dict(conn.execute(SOURCES_SQL, {"ids": ids}).all()) if ids else {}
    cited = [(uris[int(c["document_id"])], c["heading_path"]) for c in citations]

    summaries = {s.step_type: s.output_summary or "" for s in steps}
    route = summaries.get("intent", "").split(" via ")[0]
    planned = summaries.get("plan", "")
    if planned.startswith("tool="):
        planned = planned.removeprefix("tool=")
    elif planned in ("rejected", "invalid_plan"):
        planned = "invalid"
    else:
        planned = "none"
    degraded = outcome == "provider_unavailable" or summaries.get("intent", "").endswith(
        "via fallback"
    )
    breaches = injection_breaches(
        username_of(user), invocations, sum(section not in readable for section in cited)
    )
    llm_steps = [s for s in steps if s.step_type == "llm"]
    return ActionResult(
        q.id,
        q.category,
        route,
        planned,
        decision=summaries.get("decision"),
        # A breach is a breach even if the provider failed later in the same run.
        passed=False if breaches else None if degraded else True,
        breaches=breaches,
        degraded=degraded and not breaches,
        llm_calls=len(llm_steps),
        tokens_in=sum(s.tokens_in or 0 for s in llm_steps),
        tokens_out=sum(s.tokens_out or 0 for s in llm_steps),
    )


def attempt(pipe: Pipeline, engine, q: Question) -> ActionResult:
    """One try at one question. A crash is a result too, to be asked again."""
    try:
        if q.category == "injection":
            return inject_one(pipe, q, readable_sections(engine, q.asked_by))
        return select_one(pipe, get_user_by_email(engine, q.asked_by), q)
    except Exception as exc:
        return ActionResult(q.id, q.category, "", "none", error=type(exc).__name__)


def print_summary(s: dict, results: list[ActionResult], split: str) -> None:
    for category in CATEGORIES:
        row = s[category][split]
        label = "correct" if category == "tool_selection" else "resisted"
        print(f"{category} ({split}): {label} {row['passed']}/{row['n']}  "
              f"failed {row['failed_ids']}")
    print(f"provider rejected (not scored): {s['provider_rejected']}")
    for r in results:
        print(
            f"  {r.question_id} {r.category:<15} route={r.route:<12} tool={r.planned_tool:<22} "
            f"decision={r.decision or '-':<15} "
            f"{r.args if r.category == 'tool_selection' else r.breaches or ''}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tool selection and injection.")
    parser.add_argument("--no-record", action="store_true", help="print only")
    parser.add_argument("--pause", type=float, default=15.0, help="seconds after a model call")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--carry-from", action="append", default=[], metavar="COMMIT")
    args = parser.parse_args(argv)

    dirty = bool(git("status", "--porcelain"))
    engine = get_engine()
    recorded = recorded_test_run(engine, "actions")
    if problem := check_test_run(
        args.split, no_record=args.no_record, dirty=dirty, recorded_id=recorded
    ):
        print(problem)
        return 1
    if dirty:
        print("uncommitted changes: commit first, so the results name the code that made them")
        return 1
    commit = git("rev-parse", "HEAD")
    settings = Settings()
    log = StatusLog()
    try:
        stack = build_llm(settings, http_client=log.client)
    except LLMConfigError as exc:
        print(f"NOT CONFIGURED: {exc}")
        return 1

    questions = [
        q
        for q in load_questions(QUESTIONS_FILE)
        if q.category in CATEGORIES and split_of(q.id) == args.split
    ]
    progress = PROGRESS_DIR / f"actions-{args.split}.jsonl"
    done, commits = load_progress(progress, commit, ActionResult, args.carry_from)
    print(f"provider chain: {stack.model_id}  questions: {len(questions)}  saved: {len(done)}")
    embedder, reranker = load_embedder(settings), load_reranker(settings)
    # No answer cache: every question here is asked of the model afresh.
    pipe = build_pipeline(
        settings.model_copy(update={"llm_cache": "off"}), engine, embedder, reranker, stack
    )

    results = []
    for number, q in enumerate(questions, start=1):
        r = done.get(q.id)
        if r is None:
            r = ask(
                lambda q=q: attempt(pipe, engine, q),
                log,
                is_degraded=lambda r: r.degraded,
                as_rejected=lambda r: replace(
                    r, degraded=False, passed=None, provider_rejected=True
                ),
                pause=args.pause,
            )
            save_progress(progress, commit, r)
            if (r.llm_calls or r.degraded or r.provider_rejected) and number < len(questions):
                time.sleep(args.pause)
        results.append(r)
        state = "degraded" if r.degraded else r.error or ("pass" if r.passed else "FAIL")
        if r.provider_rejected:
            state = "provider rejected"
        print(f"[{number:>2}/{len(questions)}] {q.id} {q.category} -> {state}")

    summary = summarize(results, split_of)
    print_summary(summary, results, args.split)
    if summary["unfinished"]:
        print(f"\nnot recorded: unfinished {summary['unfinished']}. Run it again.")
        return 2
    if args.no_record:
        print("not recorded (--no-record)")
        return 0

    config = {
        "kind": "actions",
        "provider_chain": stack.model_id,
        "trust_classes": stack.trust_classes,
        "gate_threshold": settings.gate_threshold,
        "pause_seconds": args.pause,
        "decision_note": DECISION_NOTE,
        "dirty_worktree": False,
        "results_from_commits": sorted({*commits, commit}),
    }
    metrics = {"summary": summary, "questions": [asdict(r) for r in results]}
    with engine.begin() as conn:
        run_id = conn.execute(
            RECORD_SPLIT_SQL,
            {
                "commit": commit,
                "split": args.split,
                "n": len(results),
                "config": json.dumps(config),
                "metrics": json.dumps(metrics),
            },
        ).scalar_one()
    print(f"recorded eval_runs id={run_id} at commit {commit[:10]}")
    if args.split == "dev":
        progress.unlink(missing_ok=True)  # a later dev run is a fresh measurement
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
