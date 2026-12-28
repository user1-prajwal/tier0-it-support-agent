"""Retrieval ablation: dense, full-text, hybrid (RRF), hybrid + rerank.

    python -m eval.run_ablation                # dev split: measure, print, record a row
    python -m eval.run_ablation --prefix bge   # same, with the BGE query instruction
    python -m eval.run_ablation --no-record    # print only
    python -m eval.run_ablation --split test   # the once-only run (decision 0011)

Commit before a recorded run, so the commit hash identifies what was measured. This runner does
not write docs/EVAL.md: the report is built from the recorded rows by eval.report.
"""

import argparse
import json
import statistics
import time
from collections.abc import Callable

from sqlalchemy import text

from app.config import Settings
from app.db.session import get_engine
from app.retrieval.embedder import BGE_QUERY_PREFIX, FastEmbedEmbedder
from app.retrieval.fusion import RRF_K
from app.retrieval.rerank import FastEmbedReranker, rerank_hits
from app.retrieval.retrieve import CANDIDATES, KEEP
from app.retrieval.search import PER_ARM, dense_search, fulltext_search, hybrid_search
from eval.dataset import load_questions, missing_gold, split_of
from eval.metrics import (
    all_gold_in_top_k,
    compare_ranks,
    first_gold_rank,
    mean_reciprocal_rank,
    recall_at_k,
    sign_test_p,
)
from eval.progress import check_test_run
from eval.run_eval import (
    QUESTIONS_FILE,
    RECORD_SPLIT_SQL,
    SECTIONS_SQL,
    git,
    group_ids_of,
    recorded_test_run,
    unreachable_gold,
)

DEPTH = 10  # chunks kept per question: enough for Recall@10
METHODS = [
    ("dense", "Dense only"),
    ("fulltext", "Full-text only"),
    ("hybrid", "Hybrid (RRF)"),
    ("hybrid_rerank", "Hybrid + rerank"),
]
LABEL = dict(METHODS)
COMPARISONS = [  # (base, other): how does `other` do compared with `base`?
    ("dense", "hybrid"),
    ("fulltext", "hybrid"),
    ("hybrid", "hybrid_rerank"),
    ("dense", "hybrid_rerank"),
]

CHUNKS_SQL = text(
    "SELECT count(*) FROM chunks c JOIN documents d ON d.id = c.document_id"
    " WHERE d.status = 'active'"
)
READABLE_SQL = text(
    """
    SELECT count(*) FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE d.status = 'active'
      AND EXISTS (
          SELECT 1 FROM document_acl a
          WHERE a.document_id = d.id AND a.group_id = ANY(CAST(:group_ids AS bigint[]))
      )
    """
)
SECTION_SIZE_SQL = text(
    """
    SELECT count(*) FROM chunks c JOIN documents d ON d.id = c.document_id
    WHERE d.status = 'active' AND d.source_uri = :uri AND c.heading_path = :heading
    """
)


def build_methods(engine, embedder, reranker) -> dict[str, Callable]:
    """Each method goes from a question to a ranked list, including embedding the question."""

    def dense(question, group_ids):
        return dense_search(engine, embedder.embed_query(question), group_ids, limit=DEPTH)

    def fulltext(question, group_ids):
        return fulltext_search(engine, question, group_ids, limit=DEPTH)

    def hybrid(question, group_ids):
        hits = hybrid_search(engine, embedder, question, group_ids, limit=CANDIDATES)
        return hits[:DEPTH]

    def hybrid_rerank(question, group_ids):
        hits = hybrid_search(engine, embedder, question, group_ids, limit=CANDIDATES)
        return rerank_hits(reranker, question, hits, keep=DEPTH)

    return {
        "dense": dense,
        "fulltext": fulltext,
        "hybrid": hybrid,
        "hybrid_rerank": hybrid_rerank,
    }


def summarize(ranks: list[int | None]) -> dict:
    stats: dict = {"n": len(ranks), "mrr": round(mean_reciprocal_rank(ranks), 4)}
    for k in (1, 5, 10):
        stats[f"found_at_{k}"] = sum(1 for r in ranks if r is not None and r <= k)
        stats[f"recall_at_{k}"] = round(recall_at_k(ranks, k), 4)
    return stats


def count_all_gold(found: dict, questions: list, k: int) -> int:
    return sum(all_gold_in_top_k(found[q.id], list(q.gold), k) for q in questions)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retrieval ablation.")
    parser.add_argument("--prefix", choices=["none", "bge"], default="none")
    parser.add_argument("--no-record", action="store_true", help="print only")
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    args = parser.parse_args(argv)

    settings = Settings()
    engine = get_engine()
    if args.split == "test" and args.prefix != "none":
        print("the test split is run with the default settings only (decision 0011)")
        return 1
    if problem := check_test_run(
        args.split,
        no_record=args.no_record,
        dirty=bool(git("status", "--porcelain")),
        recorded_id=recorded_test_run(engine, "ablation"),
    ):
        print(problem)
        return 1
    questions = load_questions(QUESTIONS_FILE)
    records = [json.loads(line) for line in QUESTIONS_FILE.read_text().splitlines() if line.strip()]
    llm_drafted = sum(1 for r in records if r.get("llm_drafted") is True)

    with engine.connect() as conn:
        rows = conn.execute(SECTIONS_SQL).all()
        total_chunks = conn.execute(CHUNKS_SQL).scalar_one()
    known = {(r.source_uri, r.heading_path) for r in rows}
    models = {r.embedding_model for r in rows}

    bad = missing_gold(questions, known)
    if bad:
        print("gold labels that match no ingested section:", bad)
        return 1
    unreachable = unreachable_gold(engine, questions)
    if unreachable:
        print("questions whose gold the asker may not read:", unreachable)
        return 1
    if models != {settings.embed_model}:
        print(f"the database holds {sorted(models)},the configured model is {settings.embed_model}")
        return 1

    scored = [q for q in questions if q.answerable and split_of(q.id) == args.split]
    if not scored:
        print("no answerable questions to score in this split")
        return 1
    n = len(scored)

    embedder = FastEmbedEmbedder(
        settings.embed_model,
        cache_dir=settings.embed_cache_dir,
        query_prefix=BGE_QUERY_PREFIX if args.prefix == "bge" else "",
    )
    reranker = FastEmbedReranker(settings.rerank_model, cache_dir=settings.embed_cache_dir)
    methods = build_methods(engine, embedder, reranker)

    # Groups are read once per run: an offline evaluation changes no memberships.
    groups = {email: group_ids_of(engine, email) for email in {q.asked_by for q in scored}}

    first = scored[0]
    for method in methods.values():  # one untimed call each: the first ONNX call is slower
        method(first.question, groups[first.asked_by])

    retrieved: dict[str, dict[str, list[tuple[str, str]]]] = {}
    millis: dict[str, list[float]] = {}
    for key, method in methods.items():
        retrieved[key], millis[key] = {}, []
        for q in scored:
            started = time.perf_counter()
            hits = method(q.question, groups[q.asked_by])
            millis[key].append((time.perf_counter() - started) * 1000)
            retrieved[key][q.id] = [(h.source_uri, h.heading_path) for h in hits][:DEPTH]

    ranks = {
        key: [first_gold_rank(retrieved[key][q.id], list(q.gold)) for q in scored]
        for key in methods
    }

    method_stats = {
        key: {**summarize(ranks[key]), "median_ms": round(statistics.median(millis[key]), 1)}
        for key in methods
    }
    by_category = {}
    for category in sorted({q.category for q in scored}):
        idx = [i for i, q in enumerate(scored) if q.category == category]
        by_category[category] = {
            key: summarize([ranks[key][i] for i in idx]) for key in methods
        }
    multi = [q for q in scored if q.category == "multi_chunk"]
    multi_all = {}
    if multi:
        multi_all = {
            key: {
                "n": len(multi),
                "at_5": count_all_gold(retrieved[key], multi, 5),
                "at_10": count_all_gold(retrieved[key], multi, 10),
            }
            for key in methods
        }

    comparisons = []
    for base, other in COMPARISONS:
        better, worse, same = compare_ranks(ranks[base], ranks[other])
        p = round(sign_test_p(better, worse), 4)
        comparisons.append(
            {"base": base, "other": other, "better": better, "worse": worse, "same": same, "p": p}
        )

    final = ranks["hybrid_rerank"]
    not_first = [
        {"id": q.id, "category": q.category, "ranks": {key: ranks[key][i] for key in methods}}
        for i, q in enumerate(scored)
        if final[i] != 1
    ]

    with engine.connect() as conn:
        readable = [
            conn.execute(READABLE_SQL, {"group_ids": ids}).scalar_one() for ids in groups.values()
        ]
        gold_sections = {g for q in scored for g in q.gold}
        sizes = [
            conn.execute(SECTION_SIZE_SQL, {"uri": uri, "heading": heading}).scalar_one()
            for uri, heading in gold_sections
        ]

    print(f"ablation | split: {args.split} | n = {n} | query prefix: {args.prefix}")
    print(f"{'method':<17}{'R@1':>10}{'R@5':>10}{'R@10':>10}{'MRR':>8}{'ms':>9}")
    for key, label in METHODS:
        s = method_stats[key]
        print(
            f"{label:<17}{s['recall_at_1']:>10.3f}{s['recall_at_5']:>10.3f}"
            f"{s['recall_at_10']:>10.3f}{s['mrr']:>8.3f}{s['median_ms']:>9.1f}"
        )
    for c in comparisons:
        print(
            f"  {LABEL[c['other']]} vs {LABEL[c['base']]}: better {c['better']}, "
            f"worse {c['worse']}, same {c['same']}, p = {c['p']:.3f}"
        )
    print(f"  not ranked first by the final configuration: {[x['id'] for x in not_first]}")
    print(f"  readable chunks per asker: {min(readable)} to {max(readable)}")

    if args.no_record:
        print("not recorded (--no-record)")
        return 0

    commit, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    config = {
        "kind": "ablation",
        "query_prefix": args.prefix,
        "embedding_model": settings.embed_model,
        "rerank_model": settings.rerank_model,
        "per_arm_candidates": PER_ARM,
        "rrf_k": RRF_K,
        "rerank_candidates": CANDIDATES,
        "metric_depth": DEPTH,
        "production_keep": KEEP,
        "n_documents": len({uri for uri, _ in known}),
        "n_chunks": total_chunks,
        "n_questions_total": len(questions),
        "llm_drafted_questions": llm_drafted,
        "gold_sections": len(sizes),
        "gold_sections_split": sum(1 for size in sizes if size > 1),
        "readable_chunks_min": min(readable),
        "readable_chunks_max": max(readable),
        "dirty_worktree": dirty,
    }
    metrics = {
        "n": n,
        "methods": method_stats,
        "by_category": by_category,
        "multi_chunk_all_gold": multi_all,
        "comparisons": comparisons,
        "not_ranked_first": not_first,
    }
    with engine.begin() as conn:
        run_id = conn.execute(
            RECORD_SPLIT_SQL,
            {
                "commit": commit,
                "split": args.split,
                "n": n,
                "config": json.dumps(config),
                "metrics": json.dumps(metrics),
            },
        ).scalar_one()
    print(f"recorded eval_runs id={run_id} at commit {commit[:10]}")

    print("docs/EVAL.md is written from the recorded rows by `make report`")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())