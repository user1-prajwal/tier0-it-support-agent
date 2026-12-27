"""Confidence-gate measurement on the DEV split (answerable AND unanswerable questions).

    python -m eval.run_gate               # measure, print, record an eval_runs row
    python -m eval.run_gate --no-record   # print only

Follows docs/decisions/0004-gate-decision-rule.md, written before any number was seen.
Commit before a recorded run, so the commit hash identifies what was measured. The test split
is deliberately not available: it is run once, at the end of the project.
"""

import argparse
import json
import math
from dataclasses import asdict

from app.config import Settings
from app.db.session import get_engine
from app.retrieval.embedder import FastEmbedEmbedder
from app.retrieval.rerank import FastEmbedReranker
from app.retrieval.retrieve import CANDIDATES, KEEP, retrieve
from app.retrieval.search import dense_search
from eval.dataset import knowledge_questions, load_questions, missing_gold, split_of
from eval.gate_tuning import auc, choose_threshold, pick_signal
from eval.run_eval import (
    QUESTIONS_FILE,
    RECORD_SQL,
    SECTIONS_SQL,
    git,
    group_ids_of,
    unreachable_gold,
)

FALSE_ABSTAIN_BUDGET = 0.10  # from the decision note
SIGNALS = ("rerank", "dense")


def score_question(engine, embedder, reranker, question: str, group_ids) -> dict[str, float]:
    """Both candidate signals as CONFIDENCES (higher = more likely answerable).

    No chunk retrieved means no score, shown as -inf, so the question always abstains.
    Both searches apply the permission filter inside their own SQL.
    """
    hits = retrieve(engine, embedder, reranker, question, group_ids)
    nearest = dense_search(engine, embedder.embed_query(question), group_ids, limit=1)
    return {
        "rerank": hits[0].rerank_score if hits else -math.inf,  # best kept chunk, a raw logit
        "dense": -nearest[0].distance if nearest else -math.inf,  # negated cosine distance
    }


def jsonable(value: float) -> float | None:
    """JSON has no -inf, so a missing score is stored as null."""
    return round(value, 4) if math.isfinite(value) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the confidence gate on the dev split.")
    parser.add_argument("--no-record", action="store_true", help="print only")
    args = parser.parse_args(argv)

    settings = Settings()
    engine = get_engine()
    questions = load_questions(QUESTIONS_FILE)

    with engine.connect() as conn:
        rows = conn.execute(SECTIONS_SQL).all()
    known = {(r.source_uri, r.heading_path) for r in rows}
    if models := {r.embedding_model for r in rows} - {settings.embed_model}:
        print(
            f"the database holds {sorted(models)}, the configured model is {settings.embed_model}"
        )
        return 1
    if bad := missing_gold(questions, known):
        print("gold labels that match no ingested section:", bad)
        return 1
    if unreachable := unreachable_gold(engine, questions):
        print("questions whose gold the asker may not read:", unreachable)
        return 1

    dev = [q for q in knowledge_questions(questions) if split_of(q.id) == "dev"]
    n_yes, n_no = sum(q.answerable for q in dev), sum(not q.answerable for q in dev)
    if not n_yes or not n_no:
        print("need both answerable and unanswerable dev questions")
        return 1

    embedder = FastEmbedEmbedder(
        settings.embed_model, cache_dir=settings.embed_cache_dir, query_prefix=""
    )
    reranker = FastEmbedReranker(settings.rerank_model, cache_dir=settings.embed_cache_dir)
    groups = {email: group_ids_of(engine, email) for email in {q.asked_by for q in dev}}
    score_question(engine, embedder, reranker, dev[0].question, groups[dev[0].asked_by])  # warm-up

    scores = {
        q.id: score_question(engine, embedder, reranker, q.question, groups[q.asked_by])
        for q in dev
    }

    def column(signal: str, answerable: bool) -> list[float]:
        return [scores[q.id][signal] for q in dev if q.answerable == answerable]

    try:
        result = {
            s: {
                "auc": round(auc(column(s, True), column(s, False)), 4),
                **asdict(
                    choose_threshold(
                        column(s, True), column(s, False), max_false_abstain=FALSE_ABSTAIN_BUDGET
                    )
                ),
            }
            for s in SIGNALS
        }
    except ValueError as exc:
        print("cannot choose a threshold:", exc)
        return 1
    chosen = pick_signal(result["rerank"]["auc"], result["dense"]["auc"])
    threshold = result[chosen]["threshold"]
    false_abstained = [q.id for q in dev if q.answerable and scores[q.id][chosen] < threshold]
    wrongly_answered = [q.id for q in dev if not q.answerable and scores[q.id][chosen] >= threshold]

    print(f"gate | split: dev | answerable n = {n_yes} | unanswerable n = {n_no}")
    print(f"{'signal':<8}{'AUC':>7}{'threshold':>11}{'abstain acc':>13}{'false abstain':>15}")
    for s in SIGNALS:
        r = result[s]
        print(
            f"{s:<8}{r['auc']:>7.3f}{r['threshold']:>11.3f}"
            f"{r['abstention_accuracy']:>13.3f}{r['false_abstain_rate']:>15.3f}"
        )
    print(f"chosen by the pre-registered rule: {chosen} (threshold {threshold:.3f})")
    print(f"  answerable questions that would abstain ({len(false_abstained)}): {false_abstained}")
    print(
        f"  unanswerable questions that would be answered ({len(wrongly_answered)}): "
        f"{wrongly_answered}"
    )
    print(
        f"  scores of the chosen signal, unanswerable: "
        f"{sorted((round(scores[q.id][chosen], 2), q.id) for q in dev if not q.answerable)}"
    )
    low = sorted((round(scores[q.id][chosen], 2), q.id) for q in dev if q.answerable)[:6]
    print(f"  scores of the chosen signal, lowest six answerable: {low}")

    if args.no_record:
        print("not recorded (--no-record)")
        return 0

    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    config = {
        "kind": "gate",
        "in_sample": True,  # tuned and measured on the same dev questions
        "false_abstain_budget": FALSE_ABSTAIN_BUDGET,
        "rerank_candidates": CANDIDATES,
        "production_keep": KEEP,
        "embedding_model": settings.embed_model,
        "rerank_model": settings.rerank_model,
        "query_prefix": "none",
        "decision_note": "docs/decisions/0004-gate-decision-rule.md",
        "dirty_worktree": dirty,
    }
    metrics = {
        "n_answerable": n_yes,
        "n_unanswerable": n_no,
        "signals": result,
        "chosen_signal": chosen,
        "false_abstained": false_abstained,
        "wrongly_answered": wrongly_answered,
        "scores": [
            {
                "id": q.id,
                "category": q.category,
                "answerable": q.answerable,
                **{s: jsonable(scores[q.id][s]) for s in SIGNALS},
            }
            for q in dev
        ],
    }
    with engine.begin() as conn:
        run_id = conn.execute(
            RECORD_SQL,
            {
                "commit": commit,
                "n": len(dev),
                "config": json.dumps(config),
                "metrics": json.dumps(metrics),
            },
        ).scalar_one()
    print(f"recorded eval_runs id={run_id} at commit {commit[:10]}")
    if dirty:
        print("warning: uncommitted changes, so this commit hash does not reproduce the run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())