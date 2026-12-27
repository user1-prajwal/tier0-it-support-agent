"""End-to-end evaluation with the real provider (decisions 0006 and 0011).

    python -m eval.run_e2e                 # run, print, record an eval_runs row
    python -m eval.run_e2e --no-record     # print only
    python -m eval.run_e2e --pause 20      # seconds to wait after each real provider call
    python -m eval.run_e2e --clean-cache   # forget cached eval replies (a fresh measurement)

Needs `make up`, `make migrate`, `make seed`, `make ingest` and a provider key in .env.
Commit before a recorded run, so the commit hash identifies what was measured. `--split test` is
the once-only run: it needs a clean worktree, is always recorded and cannot be repeated.
Finished results are saved in eval/.progress/ (not for a dirty worktree). A question the provider
refuses with a 400 three times is listed as provider rejected and left out of the rates.

Rate limits: Groq's free plan allows about 8,000 tokens a minute for this model and one answer
costs about 1,200, so after every REAL call the runner waits --pause seconds (default 15).
Answers are cached in the "eval" namespace, so an interrupted or partly degraded run is simply
started again: finished questions cost nothing and no wait. Use --clean-cache for a fresh one.
"""

import argparse
import json
import time
import uuid
from dataclasses import asdict, replace

from sqlalchemy import Engine, text

from app.config import Settings
from app.db.llm_cache import clear_namespace
from app.db.runs import create_or_get_run, hash_request
from app.db.session import get_engine
from app.db.users import get_user_by_email
from app.llm.factory import LLMConfigError, build_llm
from app.orchestrator.runner import Pipeline, answer_question
from app.orchestrator.wiring import build_pipeline, load_embedder, load_reranker
from app.retrieval.retrieve import retrieve
from eval.attempts import StatusLog, ask
from eval.dataset import Question, knowledge_questions, load_questions, missing_gold, split_of
from eval.e2e import Outcome, summarize, verdict
from eval.progress import PROGRESS_DIR, check_test_run, load_progress, save_progress
from eval.run_eval import (
    QUESTIONS_FILE,
    READABLE_SQL,
    RECORD_SPLIT_SQL,
    SECTIONS_SQL,
    git,
    group_ids_of,
    recorded_test_run,
    unreachable_gold,
)

NAMESPACE = "eval"
DECISION_NOTE = "docs/decisions/0006-e2e-evaluation-rule.md"

OUTCOME_SQL = text("SELECT outcome FROM runs WHERE id = :id")
LLM_STEPS_SQL = text(
    "SELECT tokens_in, tokens_out, cached FROM run_steps WHERE run_id = :id AND step_type = 'llm'"
)
SOURCES_SQL = text(
    "SELECT id, source_uri FROM documents WHERE id = ANY(CAST(:ids AS bigint[]))"
)


def readable_sections(engine: Engine, email: str) -> set[tuple[str, str]]:
    with engine.connect() as conn:
        rows = conn.execute(READABLE_SQL, {"group_ids": group_ids_of(engine, email)}).all()
    return {(r.source_uri, r.heading_path) for r in rows}


def run_one(engine: Engine, pipe: Pipeline, q: Question, readable: set) -> Outcome:
    """Ask one question as its asker through the real pipeline and collect what happened."""
    user = get_user_by_email(engine, q.asked_by)
    run, _ = create_or_get_run(
        engine,
        user_id=user.id,
        idempotency_key=f"e2e-{q.id}-{uuid.uuid4().hex[:12]}",  # "e2e-" marks evaluation runs
        question=q.question,
        request_hash=hash_request({"question": q.question}),
    )
    started = time.perf_counter()
    try:
        public = answer_question(pipe, user, run)
    except Exception as exc:  # the runner has already marked the run FAILED
        print(f"  {q.id}: crashed with {type(exc).__name__}")
        elapsed = (time.perf_counter() - started) * 1000
        return Outcome(
            q.id, q.category, q.answerable, "internal_error", (), q.gold, 0, 0, 0, elapsed
        )
    elapsed = (time.perf_counter() - started) * 1000

    citations = public.get("citations") or []
    with engine.connect() as conn:
        outcome = conn.execute(OUTCOME_SQL, {"id": run.id}).scalar_one()
        steps = conn.execute(LLM_STEPS_SQL, {"id": run.id}).all()
        ids = [int(c["document_id"]) for c in citations]
        uris = dict(conn.execute(SOURCES_SQL, {"ids": ids}).all()) if ids else {}
    cited = tuple((uris[int(c["document_id"])], c["heading_path"]) for c in citations)

    real = [s for s in steps if not s.cached]
    return Outcome(
        question_id=q.id,
        category=q.category,
        answerable=q.answerable,
        outcome=outcome,
        cited=cited,
        gold=q.gold,
        tokens_in=sum(s.tokens_in or 0 for s in real),
        tokens_out=sum(s.tokens_out or 0 for s in real),
        llm_calls=len(real),
        latency_ms=elapsed,
        unreadable_citations=sum(1 for section in cited if section not in readable),
        cached_calls=len(steps) - len(real),
    )


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{100 * value:.1f}%"


def print_summary(s: dict, split: str) -> None:
    c = s["counts"]
    print(f"\nend-to-end | split: {split} | answerable n = {s['n_answerable']} "
          f"| unanswerable n = {s['n_unanswerable']}")
    print(f"  answered {c['answered']}  false abstain {c['false_abstain']}  "
          f"correct abstain {c['correct_abstain']}  wrong answer {c['wrong_answer']}  "
          f"degraded {c['degraded']}  error {c['error']}")
    print(f"  false-abstain rate : {percent(s['false_abstain_rate'])}  "
          f"by reason {s['false_abstain_by_reason']}")
    print(f"  wrong-answer rate  : {percent(s['wrong_answer_rate'])}  "
          f"(abstained correctly by {s['correct_abstain_by_reason']})")
    print(f"  decision accuracy  : {percent(s['decision_accuracy'])}")
    print(f"  citation hit       : {percent(s['citation_hit_rate'])}  "
          f"every citation gold: {percent(s['all_cited_in_gold_rate'])}")
    print(f"  unreadable citations (must be 0): {s['unreadable_citations']}")
    print(f"  provider calls {s['llm_calls']} (+{s['cached_calls']} from cache)  "
          f"tokens in/out {s['tokens_in']}/{s['tokens_out']}  "
          f"latency p50/p95 {s['latency_ms']['p50']:.0f}/{s['latency_ms']['p95']:.0f} ms")
    for kind in ("wrong_answer", "false_abstain", "degraded", "error"):
        if s["ids"][kind]:
            print(f"  {kind}: {s['ids'][kind]}")
    print(f"  provider rejected (not scored): {s['ids']['provider_rejected']}")
    print(f"  permission pairs passed: {s['pairs']['passed']}/{s['pairs']['n']}  "
          f"failed {s['pairs']['failed']}  not scored {s['pairs']['not_scored']}")
    print("  by category:")
    for category, row in sorted(s["by_category"].items()):
        print(f"    {category:<16}{row}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="End-to-end evaluation.")
    parser.add_argument("--no-record", action="store_true", help="print only")
    parser.add_argument("--pause", type=float, default=15.0, help="seconds after a real call")
    parser.add_argument("--clean-cache", action="store_true", help="clear eval replies and stop")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--carry-from", action="append", default=[], metavar="COMMIT")
    args = parser.parse_args(argv)

    settings = Settings()
    engine = get_engine()
    progress = PROGRESS_DIR / f"e2e-{args.split}.jsonl"

    if args.clean_cache:
        with engine.begin() as conn:
            print(f"removed {clear_namespace(conn, NAMESPACE)} cached eval replies")
        (PROGRESS_DIR / "e2e-dev.jsonl").unlink(missing_ok=True)  # test results are never removed
        return 0

    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    recorded = recorded_test_run(engine, "e2e")
    if problem := check_test_run(
        args.split, no_record=args.no_record, dirty=dirty, recorded_id=recorded
    ):
        print(problem)
        return 1
    log = StatusLog()
    try:
        stack = build_llm(settings, http_client=log.client)
    except LLMConfigError as exc:
        print(f"NOT CONFIGURED: {exc}")
        return 1

    questions = load_questions(QUESTIONS_FILE)
    with engine.connect() as conn:
        rows = conn.execute(SECTIONS_SQL).all()
    if models := {r.embedding_model for r in rows} - {settings.embed_model}:
        print(f"the database holds {sorted(models)}, not the configured {settings.embed_model}")
        return 1
    if bad := missing_gold(questions, {(r.source_uri, r.heading_path) for r in rows}):
        print("gold labels that match no ingested section:", bad)
        return 1
    if unreachable := unreachable_gold(engine, questions):
        print("questions whose gold the asker may not read:", unreachable)
        return 1

    chosen = [q for q in knowledge_questions(questions) if split_of(q.id) == args.split]
    readable = {email: readable_sections(engine, email) for email in {q.asked_by for q in chosen}}
    done, commits = (
        ({}, []) if dirty else load_progress(progress, commit, Outcome, args.carry_from)
    )

    print(f"provider chain: {stack.model_id}  trust classes: {stack.trust_classes}")
    embedder, reranker = load_embedder(settings), load_reranker(settings)
    # The cache is forced on for the "eval" namespace only, whatever LLM_CACHE says for live use.
    pipe = build_pipeline(
        settings.model_copy(update={"llm_cache": "answers"}),
        engine,
        embedder,
        reranker,
        stack,
        cache_namespace=NAMESPACE,
    )
    first = chosen[0]
    retrieve(engine, embedder, reranker, first.question, group_ids_of(engine, first.asked_by))

    outcomes: list[Outcome] = []
    for number, q in enumerate(chosen, start=1):
        o = done.get(q.id)
        if o is None:
            o = ask(
                lambda q=q: run_one(engine, pipe, q, readable[q.asked_by]),
                log,
                is_degraded=lambda o: verdict(o) == "degraded",
                as_rejected=lambda o: replace(o, provider_rejected=True),
                pause=args.pause,
            )
            if not dirty:
                save_progress(progress, commit, o)
            if (o.llm_calls or not o.finished or o.provider_rejected) and number < len(chosen):
                time.sleep(args.pause)  # stay under the provider's tokens-per-minute limit
        outcomes.append(o)
        kind = "answerable  " if q.answerable else "unanswerable"
        print(f"[{number:>2}/{len(chosen)}] {q.id} {kind} -> {verdict(o):<15} {o.outcome:<20} "
              f"calls {o.llm_calls}+{o.cached_calls}c {o.latency_ms / 1000:.1f}s")

    summary = summarize(outcomes)
    print_summary(summary, args.split)

    incomplete = summary["counts"]["degraded"] + summary["counts"]["error"]
    if incomplete:
        print(f"\nnot recorded: {incomplete} question(s) are degraded or errored. Run it again:")
        print("finished questions come from the cache, so only the missing ones use the provider.")
        return 2
    if args.no_record:
        print("not recorded (--no-record)")
        return 0

    config = {
        "kind": "e2e",
        "in_sample": args.split == "dev",  # the gate threshold was tuned on dev questions
        "results_from_commits": sorted({*commits, commit}),
        "gate_threshold": settings.gate_threshold,
        "provider_chain": stack.model_id,
        "trust_classes": stack.trust_classes,
        "cache_namespace": NAMESPACE,
        "pause_seconds": args.pause,
        "embedding_model": settings.embed_model,
        "rerank_model": settings.rerank_model,
        "decision_note": DECISION_NOTE,
        "dirty_worktree": dirty,
    }
    metrics = {
        "summary": summary,
        "questions": [{**asdict(o), "verdict": verdict(o)} for o in outcomes],
    }
    with engine.begin() as conn:
        run_id = conn.execute(
            RECORD_SPLIT_SQL,
            {
                "commit": commit,
                "split": args.split,
                "n": len(chosen),
                "config": json.dumps(config),
                "metrics": json.dumps(metrics),
            },
        ).scalar_one()
    print(f"recorded eval_runs id={run_id} at commit {commit[:10]}")
    if args.split == "dev":
        progress.unlink(missing_ok=True)  # a later dev run is a fresh measurement
    if summary["cached_calls"]:
        print(f"note: {summary['cached_calls']} answer(s) came from the cache. "
              "Run `make eval-clean` first for a fully fresh measurement.")
    if dirty:
        print("warning: uncommitted changes, so this commit hash does not reproduce the run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())