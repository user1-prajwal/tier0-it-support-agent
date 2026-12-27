"""Query-rewrite experiment on the dev split (decision 0006, addendum A). Throwaway.

    python -m eval.run_rewrite                   # compare against the newest e2e run
    python -m eval.run_rewrite --baseline-run 15 --pause 15 --no-record

For the answerable questions the gate abstained on, and for every unanswerable question: ask the
model for a rewritten search query, retrieve and rerank with THAT query, apply the same gate,
and (if it passes) answer the ORIGINAL question from the new chunks. Then apply rule 3.
Replies are cached in the "eval" namespace, so a repeated run costs nothing for finished calls.
"""

import argparse
import json
import time

from sqlalchemy import Engine

from app.answer.generate import ContextChunk, generate_answer
from app.config import Settings
from app.db.llm_cache import PostgresCacheStore
from app.db.session import get_engine
from app.db.users import User, get_user_by_email
from app.llm.cache import maybe_cached
from app.llm.factory import LLMConfigError, build_llm
from app.llm.fallback import AllProvidersFailed
from app.llm.privacy import question_message
from app.orchestrator.wiring import load_embedder, load_reranker
from app.retrieval.gate import gate_passes
from app.retrieval.retrieve import retrieve
from eval.dataset import Question, knowledge_questions, load_questions, split_of
from eval.review_e2e import load_e2e_run
from eval.rewrite import REWRITE_SYSTEM, clean_rewrite, rule_verdict, tally
from eval.run_eval import QUESTIONS_FILE, RECORD_SQL, git

REWRITE_PAUSE_SECONDS = 3.0  # a rewrite is a tiny call


def best_score(hits) -> float | None:
    return hits[0].rerank_score if hits else None


def evaluate(
    engine: Engine,
    llm,
    embedder,
    reranker,
    user: User,
    q: Question,
    baseline_verdict: str,
    threshold: float,
) -> dict:
    """What a rewrite does to one question. Raises AllProvidersFailed if the provider fails."""
    before = best_score(retrieve(engine, embedder, reranker, q.question, user.group_ids))

    reply = llm.chat(
        [{"role": "system", "content": REWRITE_SYSTEM}, question_message(q.question)],
        max_tokens=300,
        temperature=0.0,
    )
    query, rewrote = clean_rewrite(reply.text, q.question)
    hits = retrieve(engine, embedder, reranker, query, user.group_ids)  # the rewritten query
    after = best_score(hits)
    passed = gate_passes(after, threshold=threshold)

    outcome, cited, generation_calls = "no_relevant_context", (), 0
    if passed:
        chunks = [
            ContextChunk(str(h.chunk_id), str(h.document_id), h.title, h.heading_path, h.text)
            for h in hits
        ]
        result = generate_answer(llm, q.question, chunks)  # the ORIGINAL question
        if result.outcome == "provider_unavailable":
            raise AllProvidersFailed([result.error or "provider unavailable"])
        sections = {str(h.chunk_id): (h.source_uri, h.heading_path) for h in hits}
        outcome = result.outcome
        cited = tuple(sections[c.chunk_id] for c in result.citations)
        generation_calls = sum(1 for call in result.llm_calls if not call.cached)

    return {
        "id": q.id,
        "answerable": q.answerable,
        "baseline_verdict": baseline_verdict,
        "query": query,
        "rewrote": rewrote,
        "best_before": before,
        "best_after": after,
        "gate_passed": passed,
        "outcome": outcome,
        "cited": [list(section) for section in cited],
        "gold_hit": outcome == "answered" and any(s in q.gold for s in cited),
        "real_rewrite_call": not reply.cached,
        "real_generation_calls": generation_calls,
    }


def fmt(score: float | None) -> str:
    return "none" if score is None else f"{score:.2f}"


def show(row: dict, threshold: float) -> None:
    kind = "answerable" if row["answerable"] else "unanswerable"
    print(f"\n{row['id']} {kind} (run 15 verdict: {row['baseline_verdict']})")
    print(f"  query : {row['query'] if row['rewrote'] else '(rewrite failed, original kept)'}")
    print(f"  gate  : best {fmt(row['best_before'])} -> {fmt(row['best_after'])} "
          f"(threshold {threshold}) {'PASS' if row['gate_passed'] else 'fail'}")
    detail = "cited a gold section" if row["gold_hit"] else f"cited {row['cited']}"
    print(f"  result: {row['outcome']}" + (f", {detail}" if row["outcome"] == "answered" else ""))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Query-rewrite experiment on dev.")
    parser.add_argument("--baseline-run", type=int, default=None)
    parser.add_argument("--pause", type=float, default=15.0, help="seconds after an answer call")
    parser.add_argument("--no-record", action="store_true")
    args = parser.parse_args(argv)

    settings, engine = Settings(), get_engine()
    try:
        stack = build_llm(settings)
    except LLMConfigError as exc:
        print(f"NOT CONFIGURED: {exc}")
        return 1
    llm = maybe_cached(
        stack.llm,
        PostgresCacheStore(engine),
        mode="answers",
        namespace="eval",
        scope="rewrite-experiment",
        model_id=stack.model_id,
        ttl_seconds=settings.llm_cache_ttl_seconds,
    )

    baseline_id, metrics = load_e2e_run(engine, args.baseline_run)
    baseline = {q["question_id"]: q for q in metrics["questions"]}
    chosen = [
        q for q in knowledge_questions(load_questions(QUESTIONS_FILE))
        if split_of(q.id) == "dev"
        and q.id in baseline  # questions added after the baseline run have nothing to compare
        and (
            not q.answerable
            or (baseline[q.id]["verdict"] == "false_abstain"
                and baseline[q.id]["outcome"] == "no_relevant_context")
        )
    ]
    print(f"baseline: e2e run {baseline_id}. Trying {len(chosen)} questions "
          f"({sum(q.answerable for q in chosen)} answerable, "
          f"{sum(not q.answerable for q in chosen)} unanswerable).")

    embedder, reranker = load_embedder(settings), load_reranker(settings)
    rows, failed = [], []
    for q in chosen:
        user = get_user_by_email(engine, q.asked_by)
        try:
            row = evaluate(
                engine, llm, embedder, reranker, user, q,
                baseline[q.id]["verdict"], settings.gate_threshold,
            )
        except AllProvidersFailed as exc:
            print(f"\n{q.id}: provider failed ({exc})")
            failed.append(q.id)
            continue
        rows.append(row)
        show(row, settings.gate_threshold)
        if row["real_generation_calls"]:
            time.sleep(args.pause)  # stay under the tokens-per-minute limit
        elif row["real_rewrite_call"]:
            time.sleep(REWRITE_PAUSE_SECONDS)

    groups = tally(rows)
    build, reason = rule_verdict(len(groups["rescued"]), len(groups["new_wrong"]))
    print("\n" + "=" * 8 + " result " + "=" * 8)
    print(f"  rescued (answered with a gold citation) : {len(groups['rescued'])} "
          f"{groups['rescued']}")
    print(f"  answered but cited no gold section      : {groups['answered_elsewhere']}")
    print(f"  NEW wrong answers                       : {len(groups['new_wrong'])} "
          f"{groups['new_wrong']}")
    print(f"  was wrong, now abstains (information)   : {groups['fixed']}")
    print(f"  rule 3 of decision 0006: {'BUILD' if build else 'DO NOT BUILD'} - {reason}")

    if failed:
        print(f"\nnot recorded: provider failed on {failed}.")
        print("Run it again: finished calls come from the cache.")
        return 2
    if args.no_record:
        return 0
    config = {
        "kind": "rewrite_experiment",
        "baseline_eval_run": baseline_id,
        "rewrite_prompt": REWRITE_SYSTEM,
        "gate_threshold": settings.gate_threshold,
        "provider_chain": stack.model_id,
        "decision_note": "docs/decisions/0006-e2e-evaluation-rule.md (addendum A)",
        "dirty_worktree": bool(git("status", "--porcelain")),
    }
    metrics_out = {"groups": groups, "rule_build": build, "reason": reason, "questions": rows}
    with engine.begin() as conn:
        new_id = conn.execute(
            RECORD_SQL,
            {
                "commit": git("rev-parse", "HEAD"),
                "n": len(rows),
                "config": json.dumps(config),
                "metrics": json.dumps(metrics_out),
            },
        ).scalar_one()
    print(f"recorded eval_runs id={new_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())